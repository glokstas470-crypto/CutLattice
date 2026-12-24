"""Export only the chosen picture edit. Audio, thumbnails and proxies are not embedded."""

from fractions import Fraction
from pathlib import Path
from urllib.parse import quote

from .core import Invalid


def write_timeline(analysis, dest, project_dir):
    result, _, recs, choices, joins = analysis
    if not result["exact"]:
        raise Invalid(
            "An editable timeline requires an exact plan; run without --otio for diagnostics."
        )
    root = Path(project_dir).resolve()
    output_dir = dest.parent.resolve()
    if not output_dir.is_relative_to(root):
        raise Invalid(
            "--otio requires --out inside the project so references are portable."
        )
    try:
        import opentimelineio as otio
    except ImportError as exc:
        raise Invalid(
            'To export OTIO, install the optional extra: python -m pip install ".[timeline]"'
        ) from exc

    rate = float(Fraction(result["fps"]))

    def frames(value):
        return otio.opentime.RationalTime(value, rate)

    def span(start, length):
        return otio.opentime.TimeRange(frames(start), frames(length))

    timeline = otio.schema.Timeline(name=result["title"], global_start_time=frames(0))
    timeline.metadata["cutlattice"] = {
        "fps": result["fps"],
        "target_frames": result["target_frames"],
    }
    track = otio.schema.Track(name="Selected picture", kind=otio.schema.TrackKind.Video)
    timeline.tracks.append(track)
    # OTIO transitions straddle editorial cuts; they don't subtract time from a
    # track. Hide their handles in clip source_ranges (visible_range restores them).
    # A split of 1+2 for a 3-frame dissolve is explicit and deterministic.
    overlaps = [n for _, n in joins]
    rel_base = Path(*([".."] * len(output_dir.relative_to(root).parts)))
    for i, selection in enumerate(result["selection"]):
        d = recs[i][choices[i]]
        before = overlaps[i - 1] if i else 0
        after = overlaps[i] if i < len(overlaps) else 0
        if before:
            track.append(
                otio.schema.Transition(
                    name=f"Dissolve {before}f",
                    transition_type=otio.schema.TransitionTypes.SMPTE_Dissolve,
                    in_offset=frames(before // 2),
                    out_offset=frames(before - before // 2),
                )
            )
        lo = selection["source_in"] + before // 2
        hi = selection["source_out"] - (after - after // 2)
        source = d["p"].resolve().relative_to(root)
        ref = otio.schema.ExternalReference(
            target_url=quote((rel_base / source).as_posix(), safe="/"),
            available_range=span(0, selection["source_frame_count"]),
        )
        track.append(
            otio.schema.Clip(
                name=selection["shot"] + " / " + selection["take"],
                media_reference=ref,
                source_range=span(lo, hi - lo),
            )
        )
    if timeline.duration().rescaled_to(rate).value != result["frames"]:
        raise Invalid("Editable timeline duration did not match plan")
    # Use the native serializer directly: no plug-in discovery, subprocess or network.
    dest.write_text(
        otio.core.serialize_json_to_string(timeline) + "\n", encoding="utf-8"
    )
