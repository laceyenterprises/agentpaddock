from desk_feed import End, Play


def desk_messages(rehearsal):
    for cue in rehearsal.cues:
        yield Play(
            voice=cue.voice,
            at_ms=cue.at_ms,
            length_ms=cue.length_ms,
            caption=cue.title,
        )
    yield End(at_ms=rehearsal.stop_ms)


def _seconds(ms):
    tenths = (ms + 50) // 100
    seconds, fraction = divmod(tenths, 10)
    return f"{seconds}.{fraction}s" if fraction else f"{seconds}s"


def _section_heading(number, section, count):
    start = _seconds(section.at_ms)
    stop = _seconds(section.stop_ms)
    details = "quiet" if section.quiet else f"{count} cues"
    return f"{number}. {section.name} [{start}–{stop}] ({details})"


def _cue_line(cue, section, voice_names):
    voice = voice_names.get(cue.voice, f"voice {cue.voice + 1}")
    local_time = _seconds(cue.at_ms - section.at_ms)
    return f"  +{local_time} {voice}: {cue.title}"


def program_card(rehearsal, voice_names):
    lines = ["Rehearsal program"]
    by_movement = {}
    for cue in rehearsal.cues:
        by_movement.setdefault(cue.movement, []).append(cue)
    for index, section in enumerate(rehearsal.sections):
        cues = by_movement.get(index, ())
        lines.append(_section_heading(index + 1, section, len(cues)))
        lines.extend(_cue_line(cue, section, voice_names) for cue in cues)
    lines.append(f"End at {_seconds(rehearsal.stop_ms)}")
    return "\n".join(lines) + "\n"


def timing_rows(rehearsal):
    """Expose compact rows for the rehearsal card's timing column."""
    return [
        (section.name, _seconds(section.at_ms), _seconds(section.stop_ms))
        for section in rehearsal.sections
    ]
