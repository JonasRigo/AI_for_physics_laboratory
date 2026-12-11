# Run an oscillator experiment in Pax

Use a Linux terminal with Docker access and the OpenRouter key in `~/OPENROUTER_API_KEY`. On the course server, open a VS Code terminal and run:

```bash
cd /mnt/md0/DevProjects/genAI_course/Course/pydantic-ai/pydantic-lecutres/oscillator-pax
conda activate pydantic
python -m pip install 'pydantic-ai-pax==0.75.0' 'pydantic-ai-harness==0.75.0' 'pydantic-ai-slim[openrouter]==2.75.0'
docker build -t genai-oscillator-pax:1 - <<'DOCKERFILE'
FROM python:3.13-slim
RUN pip install --no-cache-dir numpy==2.4.4 scipy==1.17.1 matplotlib==3.10.8 h5py==3.16.0
ENV MPLBACKEND=Agg MPLCONFIGDIR=/tmp/mpl OPENBLAS_NUM_THREADS=1
DOCKERFILE
```

Start the TUI with this command each time you want a new experiment:

```bash
pax --agent oscillator:agent
```

Pax may ask about folder trust on first launch. Choose your setting, then wait for the chat prompt. The agent prints the host directory for this experiment. Enter the following prompts as **two turns in the same conversation**.

**1. Run the simulation**

> Simulate an ideal spring with mass 1 kg, stiffness 1 N/m, initial position 1 m and velocity 0 m/s. Take 100 forward Euler steps of 0.1 s, updating both variables from their old values. Use NumPy to save all 101 states including the initial state. Use SciPy solve_ivp at the same times as a reference. Store both trajectories and energies in oscillator.h5. Report the sample count, final time, initial and final Euler energies, and relative energy drift. Wait for my next request before plotting.

**2. Plot the saved trajectory**

> Read the completed oscillator.h5 from the previous turn. Use Matplotlib to plot velocity versus position for both saved trajectories, marking the common starting point and using equal axis scaling for this unit-frequency example. Save phase-space.png. Explain why the Euler trajectory spirals outward. Do not rerun the simulation.

Open `phase-space.png` in the printed experiment directory using the VS Code file explorer. For these parameters the Euler energy ratio is (1.01^{100}), about 2.705. The SciPy reference should stay close to the constant-energy orbit. Exit Pax with its quit command or Ctrl+C. The files remain in the experiment directory. To remove this chat’s container after exiting, substitute the printed directory name below:

```bash
docker ps -aq --filter label=oscillator.job=oscillator-YOUR_DIRECTORY_SUFFIX | xargs -r docker rm -f
```

On a quota-managed filesystem, obtain the remaining byte and inode quotas for the output filesystem. Set `LECTURE_QUOTA_PATH` to the absolute launch directory and `LECTURE_QUOTA_BYTES` and `LECTURE_QUOTA_FILES` to those verified remaining amounts. The launcher checks for 64 MiB and eight free file slots before starting.

In `build_agent`, `DockerContainer` chooses the execution workspace, `FileSystem` supplies file tools, and `Shell` supplies command execution. Pax loads the agent from this single Python file through its custom-agent interface. [Pax documentation](https://pydantic.dev/docs/ai/pax/)
