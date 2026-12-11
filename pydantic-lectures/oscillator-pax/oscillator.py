"""Load in Pax with: pax --agent oscillator:agent"""
import os
from pathlib import Path
from tempfile import mkdtemp

from pydantic_ai import Agent
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai_harness.docker_container import DockerContainer
from pydantic_ai_harness.file_system import FileSystem
from pydantic_ai_harness.shell import Shell

IMAGE = "genai-oscillator-pax:1"
INSTRUCTIONS = """You run computational physics experiments. Use write_file and
run_command to write and execute Python inside /work. Use NumPy for arrays,
SciPy for an independent numerical reference and Matplotlib for figures.
Keep a small fixed set of source files. Store all numerical results in a single
oscillator.h5. Save time, position, velocity and energy as datasets, with units,
parameters, method, code provenance and validation results. Use one writer,
chunked datasets, at most 10000 samples, and a flushed complete marker written
last. If a completed run exists, read it for follow-ups. Never overwrite an
existing trajectory to answer a plotting request. Refuse an incomplete trajectory.
For phase space plot position horizontally and velocity vertically using the
saved time order; label axes and units, indicate the initial point and save
phase-space.png. Inspect actual command output before reporting success.
Paths in /work are available to the user in the printed host directory."""


def build_agent(directory):
    key = (Path.home() / "OPENROUTER_API_KEY").read_text().strip()
    model = OpenRouterModel("openai/gpt-6-luna", provider=OpenRouterProvider(api_key=key))
    # Only the investigation directory is shared. The key stays in the Pax process.
    # Every turn can read the same trajectory through the /work mount.
    workspace = DockerContainer(
        image=IMAGE, working_dir="/work", allow_internet_access=False,
        docker_args=["--mount", f"type=bind,src={directory},dst=/work",
                     "--user", f"{os.getuid()}:{os.getgid()}", "--read-only",
                     "--tmpfs=/tmp:rw,size=64m", "--cap-drop=ALL",
                     "--memory=768m", "--memory-swap=768m", "--cpus=1",
                     "--pids-limit=64", "--ulimit", "fsize=67108864:67108864",
                     "--label", f"oscillator.job={directory.name}"],
    )
    # FileSystem writes Python scripts. Shell runs them inside the container.
    return Agent(model, 
    instructions=INSTRUCTIONS, 
    capabilities=[
        workspace, 
        FileSystem(tools=["read_file", "write_file", "list_directory"]),
        Shell(tools=["run_command"], default_timeout=45, max_output_chars=8000),
    ])

# Pax imports this module once for the chat. Each new chat gets its own directory.
root = Path.cwd()
directory = Path(mkdtemp(prefix="oscillator-", dir=root))
print(f"Experiment files: {directory}", flush=True)
agent = build_agent(directory)