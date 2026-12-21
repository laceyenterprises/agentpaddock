from cabinets import BAND_ORDER


def request_label(request):
    return f"{request.collection}/{request.number}"


def _transport_note(note):
    text = note.strip()
    return f" ({text})" if text else ""


def _load_line(item):
    return (
        f"{request_label(item.request)} in {item.cabinet}, {item.gross_g} g"
        f"{_transport_note(item.note)}"
    )


def _accepted_sections(accepted):
    by_band = {band: [] for band in BAND_ORDER}
    for item in accepted:
        by_band[item.handling].append(item)
    for band in BAND_ORDER:
        if by_band[band]:
            yield band, by_band[band]


def _stats(manifest):
    yield f"Packed: {len(manifest.accepted)}"
    yield f"Rejected: {len(manifest.rejected)}"
    yield f"Total packed mass: {manifest.total_g} g"


def _cabinet_summary(manifest):
    if manifest.accepted:
        yield "Cabinet styles"
        for label, count in sorted(manifest.cabinet_counts().items()):
            yield f"- {label}: {count}"


def render_manifest(manifest, exhibition):
    if not exhibition.strip():
        raise ValueError("exhibition needs a title")
    lines = [exhibition.strip(), *_stats(manifest)]
    for band, items in _accepted_sections(manifest.accepted):
        lines.extend(["", f"Handling: {band}"])
        lines.extend(f"- {_load_line(item)}" for item in items)
    if manifest.rejected:
        lines.extend(["", "Rejected loads"])
        lines.extend(
            f"- {request_label(item.request)}: {item.reason}"
            for item in manifest.rejected
        )
    if manifest.accepted:
        lines.append("")
        lines.extend(_cabinet_summary(manifest))
    return "\n".join(lines) + "\n"
