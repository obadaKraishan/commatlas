# The Kaggle tagging kernel

`kernel.py` runs an open model on Kaggle's T4 x2 with vLLM and tags works with
`commatlas.tagging`, as `commatlas tag` does on a laptop. `build.py` writes the kernel to
`build/<job>/` (gitignored), with a payload inside the script:
- the commatlas and reliacode wheels (reliacode at its pinned commit);
- the codebook;
- the ids to tag;
- the settings: vLLM's version, the context, the seed, the workers and the call limit;
- each model's pinned weights and server variants.

The tracked files hold code only.

| Job | Works | Texts from |
|---|---|---|
| `smoke` | 8 invented works (one longer than the context, to test the refusal) | the payload |
| `pilot` | the 29 pilot works | the private dataset |

`build.py dataset` writes the private dataset: the ids, titles and abstracts of the 29 pilot and
294 gold works, and nothing else.

## Running it
```bash
uv run python kaggle/tag/build.py smoke
kaggle kernels push -p kaggle/tag/build/smoke --accelerator NvidiaTeslaT4   # private (gate-checked)
kaggle kernels status obadakraishan/commatlas-tag-smoke
kaggle kernels output obadakraishan/commatlas-tag-smoke -p data/interim/tags/kaggle/smoke
```

- **The dataset** is created once with `kaggle datasets create -p kaggle/tag/build/dataset`. That
  needs the maintainer's `RELEASE_APPROVED`. Check that it is private while signed out.
- **Never run `kaggle datasets metadata --update` on it:** a metadata update can make a dataset
  public.

## What the kernel fetches and keeps
- **Fetched:** one pinned vLLM version (only when the image lacks it) and the weights at their
  commit. Nothing else is installed: the two wheels go in with `--no-deps`.
- **Kept**, in `/kaggle/working` (private, like the kernel):
  - each run's manifest, ledger, parts and invocations;
  - `summary.json`: the versions, the variant that started, the rate, the tokens and the GPU
    memory peaks;
  - the kernel's log and the server's log.

  A log line that holds an 8-word piece of any unit is dropped before the run ends, so no
  title, abstract or answer is in a log.
