# Observer

## 1. The lifecycle

```mermaid
flowchart TD
    A[Wake up] --> B[Read checkpoint]
    B --> C[Run up to four simulations]
    C --> D{Numerical checks passed?}
    D -->|Yes| E[Ask observer to assess results]
    D -->|No| F[Ask observer to repair code]
    F --> G[Save proposed replacement]
    E --> H[Save assessment]
    G --> I{Three consecutive failures?}
    I -->|Yes| J[Stop]
    I -->|No| K[Sleep]
    H --> L{All trials completed?}
    L -->|Yes| M[Calculate statistics and plot]
    L -->|No| K
    K --> A
```

## 2. Wake up and read the checkpoint

```python
async def observe():
    failures = 0

    while True:
        with locked(), h5py.File(JOB, "r+") as f:
            start = int(f.attrs["committed"])
            target = int(f.attrs["target"])
            source = f.attrs["source"]
            delay = int(f.attrs["interval"])
```

At the beginning of every iteration, Python retrieves the experiment's current state.

| Variable | Example | Meaning |
|---|---|---|
| `start` | `8` | Eight simulations have completed |
| `target` | `100` | Total number requested |
| `source` | `"def solve(...)"` | Current simulation code |
| `delay` | `30` | Seconds to sleep between batches |

Reading these values again is important because the observer may have replaced the simulation code during the previous iteration.

## 3. Run simulations and collect errors

```python
batch = []
error = ""

try:
    for seed in range(start, min(start + 4, target)):
        batch.append(await trial(seed, source))

except Exception as exc:
    error = str(exc) or type(exc).__name__
```

Python executes up to four simulations sequentially.

Each `trial()` runs the generated code inside Docker and checks:

- Whether the returned array has the correct dimensions.
- Whether all numbers are finite.
- Whether the system actually evolved.
- Whether relative energy drift remains below \(10^{-6}\).
- Whether the centre of mass remains stationary.

If any check fails, Python captures the exception and proceeds to the observer.

## 4. Prompt the observer agent

This is where the LLM enters the lifecycle.

```python
prompt = json.dumps(
    dict(
        source=source,
        accepted=batch,
        failure=error,
    )
)

response = await observer.run(
    prompt,
    usage_limits=UsageLimits(request_limit=3),
)
```

Python automatically constructs a prompt containing the simulation code, successful measurements, and any error.

For example, the model might receive:

```json
{
    "source": "def solve(initial): ...",
    "accepted": [],
    "failure": "Conservation check failed, relative energy drift 0.034"
}
```

The observer was configured with a structured output:

```python
class Review(BaseModel):
    diagnosis: str
    replacement: str | None = None
```

Consequently, the model can return something like:

```json
{
    "diagnosis": "The integration tolerances are too loose.",
    "replacement": "def solve(initial): ..."
}
```

The replacement contains the complete corrected Python function.

## 5. Apply the repair

```python
note = response.output.diagnosis

repair = response.output.replacement if error else None
```

Python only accepts a proposed repair when a simulation has failed.

```python
if repair and len(repair) <= 16000:
    f.attrs["source"] = repair
```

The corrected code is stored in the HDF5 file.

Because the failed simulation never advanced the checkpoint, the next iteration retries the **same initial conditions using the corrected code**.

## 6. Prevent infinite repair loops

```python
failures = failures + 1 if error else 0
```

A successful batch resets the counter.

```python
if failures >= 3:
    f.attrs["state"] = "stopped after three failures"
    return
```

This limits repeated model calls when the agent cannot resolve a problem.

## 7. Sleep and wake up

```python
f.attrs["state"] = "sleeping"

await asyncio.sleep(delay)
```

`asyncio.sleep(30)` suspends the coroutine for 30 seconds.

During this time:

- No additional LLM calls occur.
- No simulations execute.
- The background process remains alive.
- Pax can inspect the checkpoint.

Once the timer expires, execution returns to the beginning of `while True`.

## An important architectural limitation

Looking back at your original request, the current implementation is a **batch supervisor**. The simulation and observation happen sequentially.

What you originally described sounds more like an **independent watchdog agent**:

```mermaid
flowchart LR
    A[Simulation process] -->|Writes progress| B[(HDF5)]
    C[Observer agent] -->|Periodically reads| B
    C --> D{Healthy?}
    D -->|Yes| E[Sleep 30 seconds]
    E --> C
    D -->|No| F[Diagnose and repair]
    F --> G[Restart simulation]
    G --> A
```

In that architecture, the simulation continues computing while the observer sleeps. The observer wakes periodically to check whether the process is alive, whether progress has stalled, and whether the numerical results are physically sensible.