# Live Pydantic AI notebooks for physics

Open the notebooks in order in JupyterLab. Each presents a complete application and runs independently. The cells show the agent definitions, tool contracts and actual model calls. Start each class with a fresh kernel. Use the optional variations as discussion or homework when live model calls take longer.

| Lecture | Application | 
| --- | --- | --- |
| [1](01-terminal.ipynb) | Read a published figure and turn its image and caption into a typed reproduction brief | 
| [2](02-library.ipynb) | Build a paper-research agent with workspace access, dependencies and a toolset |
| [3](03-research.ipynb) | Run generated simulation code with lifecycle hooks, deadlines and scientific checks |

## Present in RISE

From this directory, use a Python 3.13 environment with the course requirements installed.

```sh
python -m pip install -r requirements.txt
python -m jupyterlab --no-browser --port=8888
```