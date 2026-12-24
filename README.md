# CutLattice

[![Verify](https://github.com/glokstas470-crypto/CutLattice/actions/workflows/test.yml/badge.svg)](https://github.com/glokstas470-crypto/CutLattice/actions/workflows/test.yml) · [MIT license](LICENSE) · Python 3.10+

**One take per shot. Exactly the frame count you promised.** A local short-film planning tool: compare exported takes, choose a visually continuous sequence under an exact frame budget, inspect head and tail frames, and see which lengths are possible when the requested runtime isn't.

![Night crossing: actual frames from three selected takes](docs/demo.png)

[Watch the 3-second demo](docs/demo.mp4) · [Downloadable example review](docs/example-review.html) · [Русская инструкция](docs/ru.md)

For example, three 30-second shots joined with two half-second dissolves make **89 seconds, not 90**. CutLattice shows the shortfall before export; if you have alternate takes, it looks for a combination that fits.

## Quick start

From the project directory with Python 3.10+ and FFmpeg/ffprobe on PATH:

```sh
python -m cutlattice demo cove-demo
python -m cutlattice plan cove-demo/project.json --out cove-review --preview
```

Open `cove-review/review.html`. Six original, procedurally animated lighthouse takes; the selected ones should total **72/72** frames at 24 fps. The zero-upload visual report contains contact sheets, compared frames, difference maps and an auditable plan. The optional muted 480px MP4 is a review proxy, decoded again to confirm its length. No accounts, Python runtime dependencies or model downloads. Tk desktop shell: `python -m cutlattice gui`.

## Take the cut into an editor

To keep the chosen shots editable rather than rebuilding the plan by hand, install the optional native OpenTimelineIO writer once (from this source checkout):

```sh
python -m pip install ".[timeline]"
python -m cutlattice plan cove-demo/project.json --out cove-demo/edit --otio
```

Import `cove-demo/edit/timeline.otio` into an OTIO-capable editor. It references the selected, full-resolution source clips, not the small proxy. Each stays a separate clip with its source trim; overlaps become frame-counted SMPTE dissolves. Only exact plans can be exported. The output directory must be inside the project: move the **entire project** to preserve relative media URLs. The file reveals selected source filenames but contains no media, absolute paths, rejected takes or voice guide. It creates **one video track only**, not audio, effects or a mastered film. Check your editor’s relink and transition support against the review; individual editor imports are not certified. For review without installation or media links, keep using plain `plan`. The same OTIO checkbox is available in the desktop window.

## Your footage

Sort alternatives into one subfolder per shot, e.g. `film/01 Approach/*.mp4`, `film/02 Reveal/*.mp4`. Run `python -m cutlattice init film --fps 24 --frames 2160`, check the manifest, then `python -m cutlattice plan film/project.json --out review-1`. Pin a take with `--pin "02 Reveal=take-2"`. Output goes in a **new folder**. Your originals are never rewritten.

* The target is integer frames, e.g. 2160 at 24 fps means exactly 90 s. Source `in_frame` (inclusive), `out_frame` (exclusive) define a named trimmed variant. No automatic trimming or time stretching.
* Each join is `{"kind":"match","overlap_frames":6}` (favor compatible composition) or `{"kind":"cut"}` (deliberately change the picture). Subtract overlap once. A take shorter than or equal to incoming+outgoing reserved handles is excluded, not grounds to discard a valid alternative.
* Optional shot fields: `head_ref`/`tail_ref` (relative PNG or JPEG), `pin`, `end_window:[earliest,latest]` (both bounds inclusive, measured at the timeline's end-exclusive shot boundary). Optional integer `penalty` on each take: higher is less preferred.
* Optional root field `voice_wav`: a PCM WAV starting at zero. Check that its final declared sample exists, round required video frames **up**, report overruns. Does not mix audio or understand spoken information.
* Fixed order, one take per shot. The search keeps the least-cost history per (last take, elapsed frames). Exact runtime takes precedence over cost; optional cues are hard constraints. If impossible, report the nearest reachable runtimes below and above plus take lists. A near fit cannot be rendered until you adjust the target. For an exact tie, costs then shorter length, then manifest order resolve it.
* Costs are weak composition/color clues: summed mean absolute RGB differences of letterboxed 96×96 images, 0–1000 per match or approved reference, plus the human-assigned preference. This is not identity recognition, motion continuity, duplicate/flicker removal, or artistic assessment. Compare the actual images and override. Two black frames look identical even if the action changed.
* Source formats MP4/MOV/M4V/MKV/WebM, local paths inside the project. Constant project frame rate (including rational rates like 24000/1001), square pixels, no pending rotation, at most 180 s and 8192 px/side per source. Conform VFR explicitly first. Up to 50 shots, 160 listed takes, 32 per shot; large reachable-state sets have a safety cap. A single preview dissolve is limited by FFmpeg to 60 seconds; planning still works above that.
* The project and media never leave the machine. The HTML contains reference images and thumbnails of **unselected as well as selected** takes; review before sharing. No full local paths or camera metadata are included in `plan.json`; resolve IDs via your private manifest.

Needs FFmpeg with `libx264` for demo/proxy, and Tk only for desktop mode. CLI exits 0 for exact/success, 2 for a near-fit report, 1 for an error. `plan.json` is not an NLE EDL; use the optional OTIO export for an editable picture cut. Full-resolution mastering remains in your editor.

**What has been verified?** [Automated and field validation](docs/validation.md) covers exact durations, impossible budgets and five camera-footage scenarios. [See the comparison](docs/landscape.md) for when to use a full editor instead.
