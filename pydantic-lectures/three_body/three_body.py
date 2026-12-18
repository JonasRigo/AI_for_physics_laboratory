"""Lecture 4 | Run from this directory in the pydantic Conda environment.

Activate the course environment: conda activate pydantic
Use the oscillator image from Lecture 3. If missing, build it once with:
docker build -t genai-oscillator-pax:1 - <<'EOF'
FROM python:3.13-slim
RUN pip install numpy scipy matplotlib h5py
ENV OPENBLAS_NUM_THREADS=1
EOF
Start:    pax --agent three_body:agent
Ask:      Write the three-body integrator and start 12 trials in log mode.
          Check every 30 seconds. Plot the final states when finished.
Exit Pax after start_experiment returns. The observer keeps working.
Resume:   pax --agent three_body:agent --continue
Ask:      Check the project status. Show the code and explain the final-state statistics.
Memory demo: ask "Remember that I prefer sample standard deviations in reports."
Start a fresh Pax chat without --continue. Ask "What reporting preference did I save?"
For a short compaction demo, set max_messages=8 and keep_messages=4 below.
Watch:    tail -f observer.log
The observer checks batches of four. It sleeps between batches and stops at
completion or after three failed attempts. Restart it manually if the host stops.
Terminal: python three_body.py status   or   python three_body.py resume
Use a new directory for a new experiment. One directory holds one project.
"""
import asyncio
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import h5py
import numpy as np
from pydantic import BaseModel, Field
from pydantic_ai import Agent, UsageLimits
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.workspaces import Workspace
# Memory saves notes across chats. Compaction shortens a long conversation.
from pydantic_ai_harness.memory import Memory, SqliteMemoryStore
from pydantic_ai_harness.compaction import SummarizingCompaction
from pydantic_ai_harness.docker_container import DockerContainer, DockerContainerBackend

ROOT = Path(__file__).resolve().parent
JOB = ROOT / "experiment.h5"
IMAGE = "genai-oscillator-pax:1"

# 1. Pax handles conversation history. The observer has a separate, smaller task.
model = OpenRouterModel("openai/gpt-6-luna", provider=OpenRouterProvider(
    api_key=(Path.home() / "OPENROUTER_API_KEY").read_text().strip()))

# Simualtion specifications
SPEC = """Write Python defining solve(initial). Use NumPy and scipy.integrate.solve_ivp
with DOP853, rtol=1e-10, atol=1e-12. Integrate from t=0 to t=5.
initial is a float array with three rows [x,y,vx,vy]. Return a (3,4) NumPy
array at t=5. Check solver success. Three equal unit masses in 2D, G=1.
Acceleration of i is the sum over j != i of (r_j-r_i)/(|r_j-r_i|²+0.01²)^1.5.
No file I/O, prints, random numbers or example calls. The harness supplies
perturbed initial states, runs the code, checks conservation, and plots."""

# Memory gives the agent tools for editing project notes. It loads the note
# named MEMORY.md from SQLite even when Pax starts a fresh conversation.
memory = Memory(store=SqliteMemoryStore(database=ROOT / "memory.sqlite3"))

# Beyond 32 messages, a separate model call summarizes the older conversation.
# Keep the latest 10 messages in detail so the agent can continue its current task.
# These limits count model messages, including tool exchanges, and not just user turns.
compaction = SummarizingCompaction(
    model=model,
    max_messages=32,
    keep_messages=10,
    model_settings={"max_tokens": 1200},
)

agent = Agent(model, 
            model_settings={"max_tokens": 1800},
            capabilities=[memory, compaction], 
            instructions="""Answer the current user request. Only launch or resume simulations when explicitly requested.
Save durable preferences and agreed project decisions in MEMORY.md using the
memory tools. Keep this note concise. Check status for current measurements
and progress, since an older conversation summary may be out of date.
When asked to start an experiment, submit the source once via start_experiment.
When asked to resume a stopped job, use resume_observer. For results, call status
and report the plot path and statistics. The following specification applies only
when the user requests a new experiment.\n""" + SPEC)


class Review(BaseModel):
    diagnosis: str
    replacement: str | None = Field(default=None, description="Complete repaired source only on failure")


# Each review starts with a fresh batch and solver source. Only the interactive
# agent needs conversation compaction and writes long-term project notes.
observer = Agent(model, 
                model_settings={"max_tokens": 1800}, 
                output_type=Review, 
                instructions=SPEC + """
You supervise a numerical experiment. Inspect the latest batch and its checks.
On success give one short sanity assessment. On failure diagnose and repair
the submitted function, preserving the physical problem. Return plain Python.""")


# 2. Each seed defines one reproducible experiment. All trials start near
# the figure-eight orbit, with zero centre-of-mass velocity.
# The seed fixes the random velocity kicks so a retry starts from exactly the same state.
def initial_state(seed):
    state = np.array([[-.97000436, .24308753, .466203685, .43236573],
                      [.97000436, -.24308753, .466203685, .43236573],
                      [0., 0., -.93240737, -.86473146]])
    state[:, 2:] += np.random.default_rng(seed).normal(0, .02, (3, 2))
    # Subtract the mean velocity so the centre of mass stays at rest.
    state[:, 2:] -= state[:, 2:].mean(axis=0)
    return state


# Compute the conserved energy independently of the generated integrator.
# For unit masses, sum the kinetic energies and subtract the softened attraction of each distinct pair.
def energy(state):
    r = state[:, :2]
    kinetic = .5 * np.sum(state[:, 2:] ** 2)
    potential = sum(1 / np.sqrt(np.sum((r[i]-r[j])**2) + .01**2)
                    for i, j in [(0, 1), (0, 2), (1, 2)])
    return kinetic - potential


# 3. Pydantic's workspace API writes and runs the generated program in Docker.
# Only JSON crosses back. No host files, credentials or network are mounted.
# Append a short driver to the model’s solve function and decode its printed final state as a NumPy array.
async def simulate(source, initial):
    backend = DockerContainerBackend(
        image=IMAGE, working_dir="/tmp", allow_internet_access=False,
        docker_args=["--read-only", "--tmpfs=/tmp:size=32m", "--cap-drop=ALL",
                     "--cpus=1", "--memory=512m", "--pids-limit=48"])
    try:
        box = Workspace(backend)
        driver = f"""
import json, numpy as np
result = solve(np.array({initial.tolist()}))
print(json.dumps(np.asarray(result).tolist()))
"""
        await box.write_text("simulation.py", source + driver)
        result = await box.run(["python", "simulation.py"], timeout=30)
        if result.exit_code:
            raise ValueError(result.stderr[-1200:])
        return np.asarray(json.loads(result.stdout), dtype=float)
    finally:
        if backend.ref:
            await DockerContainer().destroy(backend.ref)


# 4. One HDF5 file is the project's memory. Brief file locks let Pax read
# between checkpoints. A separate lock ensures only one observer can run.
# Serialize access to the project file. Each with locked() block waits for the directory lock.
@contextmanager
def locked():
    lock = os.open(ROOT, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Run the caller’s indented block here. The finally clause releases the lock even on error.
        yield
    finally:
        os.close(lock)


# Check the filesystem that holds the project before creating or resuming a job.
# Verify its quota policy first, then check available bytes and file slots.
def preflight():
    # Up to 100 trials take under 1 MiB. Reserve 64 MiB for source, logs and PNG.
    mount = subprocess.check_output(["findmnt", "-n", "-o", "SOURCE", "-T", ROOT], text=True)
    options = Path("/proc/fs/ext4") / Path(mount.strip().split("[")[0]).name / "options"
    if not options.exists() or "noquota" not in options.read_text().splitlines():
        raise RuntimeError("This course preflight requires ext4 with verified noquota for bytes and inodes.")
    space = os.statvfs(ROOT)
    if space.f_bavail * space.f_frsize < 64 << 20 or space.f_favail < 8:
        raise RuntimeError("Insufficient storage for this experiment.")


# Pax calls this tool with the generated source and the requested batch schedule.
# Create the datasets once and close the file before handing control to the observer.
@agent.tool_plain
def start_experiment(source: str, trials: int = 12, interval_seconds: int = 30) -> str:
    """Save solve(initial) and launch the observer. Each batch contains up to four trials."""
    if not 2 <= trials <= 100 or not 5 <= interval_seconds <= 600 or len(source) > 16000:
        return "Use 2–100 trials, 5–600 seconds and at most 16000 source characters."
    preflight()
    with locked():
        if JOB.exists():
            return "Existing project. Use status or resume_observer."
        with h5py.File(JOB, "x") as f:
            f.attrs.update(target=trials, interval=interval_seconds, committed=0,
                           source=source, specification=SPEC, state="starting", last="Starting")
            # Each trial stores two snapshots (initial and final), three bodies and four values per body.
            f.create_dataset("states", (trials, 2, 3, 4), chunks=(1, 2, 3, 4), dtype="f8")
            f.create_dataset("errors", (trials,), chunks=True, dtype="f8")
            f.create_dataset("log", (0,), maxshape=(None,), chunks=True, dtype=h5py.string_dtype())
    return resume_observer()


# Launch this same script in a separate session so closing Pax leaves the trials running.
# A second launch returns immediately if another process already holds the observer lock.
@agent.tool_plain
def resume_observer() -> str:
    """Start a detached observer from the last committed trial."""
    if not JOB.exists():
        return "Start an experiment first."
    preflight()
    # The child inherits this lock. The operating system releases it on exit.
    with open(__file__) as lease, open(ROOT / "observer.log", "a") as log:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "The observer is already running."
        # Pass the open lock descriptor to the child and redirect its terminal output to observer.log.
        process = subprocess.Popen([sys.executable, __file__, "observe", str(lease.fileno())],
                                   start_new_session=True, pass_fds=(lease.fileno(),),
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    return f"Observer launched (PID {process.pid}). Use status to check progress in {ROOT}."


# Inspect the current solver, including any repair made since the original chat.
# Read the source stored in the latest checkpoint so this also works after restarting Pax.
@agent.tool_plain
def show_integrator() -> str:
    """Return the Python function currently used for the simulation."""
    with locked():
        if not JOB.exists():
            return "No experiment yet."
        with h5py.File(JOB, "r") as f:
            return f.attrs["source"]


# Combine the saved trial count with a live check of the observer lock.
# If we can acquire it, the previous observer exited without updating its saved state.
@agent.tool_plain
def status() -> str:
    """Read the latest checkpoint, observer note and final statistics."""
    with locked():
        if not JOB.exists():
            return "No experiment yet."
        with h5py.File(JOB, "r") as f:
            a = f.attrs
            state = a["state"]
            if state in ("starting", "running", "sleeping"):
                with open(__file__) as lease:
                    try:
                        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        state = "interrupted; resume the observer"
                    except BlockingIOError:
                        pass
            return (f"{state}: {a['committed']}/{a['target']}. {a['last']}\n"
                    + a.get("summary", ""))


# 5. The timer wakes a supervisor. A failed trial stays at the same seed.
# Flush the numerical data first, then advance the committed count.
# Run one initial condition in Docker and check the returned state before accepting the trial.
async def trial(seed, source):
    initial = initial_state(seed)
    final = await simulate(source, initial)
    if final.shape != (3, 4) or not np.isfinite(final).all() or np.allclose(initial, final):
        raise ValueError("Invalid or unchanged final state")
    drift = abs(energy(final) / energy(initial) - 1)
    # For equal masses, column means give the centre-of-mass position and velocity.
    if not np.isfinite(drift) or drift > 1e-6 or np.max(abs(final.mean(axis=0))) > 1e-6:
        raise ValueError(f"Conservation check failed, relative energy drift {drift}")
    with locked(), h5py.File(JOB, "r+") as f:
        f["states"][seed] = [initial, final]
        f["errors"][seed] = drift
        # Save the arrays before publishing the count that tells a resumed run where to start.
        f.flush()
        f.attrs["committed"] = seed + 1
    return {"seed": seed, "energy_drift": drift, "final": final.tolist()}


# 6. Statistics and plotting use only accepted samples. Rows identify bodies,
# columns are x, y, vx, vy in dimensionless units.
# Average across trials for each body, then plot the final positions and their sample means.
def finish(f):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # Index 1 selects the final snapshot. Averaging over axis 0 combines trials, keeping bodies separate.
    final = f["states"][:, 1]
    mean = final.mean(axis=0)
    # Use N − 1 in the denominator to estimate variance from a sample of N trials.
    std = final.std(axis=0, ddof=1)
    fig, ax = plt.subplots(figsize=(7, 5))
    for i in range(3):
        ax.scatter(*final[:, i, :2].T, label=f"Body {i+1}", alpha=.65)
        ax.scatter(*mean[i, :2], color="black", marker="+", s=100)
    ax.set(xlabel="x", ylabel="y", title="Final positions at t = 5 · crosses mark sample means")
    ax.set_aspect("equal", adjustable="datalim")
    ax.legend()
    path = ROOT / "final-positions.png"
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    f.attrs["mean"] = mean
    f.attrs["sample_sd"] = std
    f.attrs["summary"] = f"Rows: bodies. Columns: x,y,vx,vy. Mean {mean}; sample SD {std}. Plot: {path}"
    f.attrs["state"] = "complete"


# Run up to four trials, ask the review agent to assess them, then sleep between batches.
# On waking, read the checkpoint again so a repaired solver retries the first unfinished seed.
async def observe():
    failures = 0
    while True:
        with locked(), h5py.File(JOB, "r+") as f:
            start, target = int(f.attrs["committed"]), int(f.attrs["target"])
            if start == target:
                finish(f)
                return
            source, delay = f.attrs["source"], int(f.attrs["interval"])
            f.attrs["state"] = "running"
        batch = []
        error = ""
        try:
            for seed in range(start, min(start + 4, target)):
                batch.append(await trial(seed, source))
        except Exception as exc:
            error = str(exc) or type(exc).__name__

        # Prompt the observer with actual measurements or the process failure.
        prompt = json.dumps(dict(source=source, accepted=batch, failure=error))
        try:
            async with asyncio.timeout(60):
                response = await observer.run(prompt, usage_limits=UsageLimits(request_limit=3))
            note = response.output.diagnosis
            # Only a failed numerical trial can trigger a change to the solver.
            repair = response.output.replacement if error else None
        except Exception as exc:
            note, repair = f"Review unavailable: {type(exc).__name__}", None

        # A successful batch resets the counter. Three consecutive failed batches stop automatic retries.
        failures = failures + 1 if error else 0
        with locked(), h5py.File(JOB, "r+") as f:
            log = f["log"]
            log.resize(len(log)+1, axis=0)
            log[-1] = json.dumps(dict(time=time.time(), source=source, error=error, review=note))
            if repair and len(repair) <= 16000:
                f.attrs["source"] = repair
            f.attrs["last"] = error + " " + note
            print(f"{time.ctime()}  {f.attrs['committed']}/{target}  {error} {note}", flush=True)
            if failures >= 3:
                f.attrs["state"] = "stopped after three failures"
                return
            if f.attrs["committed"] == target:
                finish(f)
                return
            f.attrs["state"] = "sleeping"
        # Release the file lock before sleeping so Pax can inspect the checkpoint.
        await asyncio.sleep(delay)


# Pax imports the tools above. Running this file directly selects the worker or a terminal command.
if __name__ == "__main__":
    if sys.argv[1:2] == ["observe"]:
        with os.fdopen(int(sys.argv[2])) as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            asyncio.run(observe())
    elif sys.argv[1:] == ["resume"]:
        print(resume_observer())
    else:
        print(status())
