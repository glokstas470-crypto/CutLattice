# Reproduce the camera-footage checks

CutLattice can be evaluated on actual, independently sourced camera footage rather than only on its procedural demo. These five controls test edit decisions and frame arithmetic. They **do not** test acting quality, subtle drift, identity preservation, speech synchronization or real AI-generated shots.

## One-time setup

1. Open the [Xiph.org test-media catalogue](https://media.xiph.org/video/derf/). From the entries **FourPeople**, **Johnny**, **KristenAndSara**, **vidyo1** and **vidyo3**, download each **Lossy WebM** into one folder; keep the original filenames. The catalogue lists all five as public domain. Total download is about 40 MB (decimal). Do not select the 831 MB Y4M alternatives.
2. Use Python 3.10 or newer and FFmpeg/ffprobe with an H.264 encoder named libx264. In the CutLattice source directory run:

   ```sh
   python scripts/check_field.py "/path/to/the/five/files"
   ```

   The test runner makes **no network requests**. It verifies the five input SHA-256 digests, writes derived clips in a fresh temporary directory, invokes the real CutLattice CLI, independently decodes the resulting proxy with ffprobe, then verifies the source and fixture bytes were not modified. Standard output is a JSON array of results; progress goes to standard error. A failure returns a nonzero exit status. To inspect only the generated fixtures, add `--prepare-only NEW_FOLDER` instead. That folder must not already exist.

## Cases and expected results

Each test makes two 48-frame copies from consecutive two-second windows of a 720p recording, at 320×180 and 24 fps. A third copy deliberately inverts the second shot's colors. This normalization and corruption occur **only in the test fixture builder**, not inside the planner. The negative takes are listed first to avoid rewarding accidental first-in-list selection.

| Source | Decision under test | Requested | Expected result |
|---|---|---:|---|
| FourPeople | Match into the unmodified continuation | 96 | Unchanged take; 96-frame silent proxy |
| Johnny | Trim three frames at the head, dissolve for six | 87 | Unchanged take; 45 + 48 − 6 = 87 |
| KristenAndSara | Deliberate cut; prefer the negative by a manual penalty on the other take | 96 | Negative take; zero *charged* visual cost |
| vidyo1 | Budget cannot be met | 100 | Closest feasible: 96; no proxy; explicit preview request refused |
| vidyo3 | Explicitly pin the otherwise disfavored negative | 96 | Negative take; pin beats color continuity |

The test also verifies each half-open timeline interval, parseable receipt, video-only exact proxies, the near-fit exit code and absence of temporary paths in the HTML review. Camera footage, derived test clips and their pixels are **not distributed** with the project. A pass means these five controlled scenarios behaved as specified; it is not a general perceptual benchmark or creator usability study.

### Editable-timeline check (optional)

After installing `python -m pip install ".[timeline]"`, pass `--otio` to the same field command. Four exact plans must yield four independently readable, video-only OTIO timelines as well as the decoded proxies; the impossible target must reject explicit OTIO export without leaving an output folder. The reader checks every selected source link, every visible source range including transition handles, and the six-frame dissolve at timeline frame 39 for Johnny. The hashes and frames observed on these same five source recordings are in [the editable-timeline run](field-otio-results.json). No camera frames are in that file. Editor-specific import, relinking, color rendition and dissolve curves are not verified by parsing OTIO.
