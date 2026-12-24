# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Focused tests for tools/generate_test_report.py: each row's section of the PDF
shows that row's own photos. The rest of the module is covered by
tests/test_report_tools.py."""
import fitz  # PyMuPDF
from PIL import Image

import tools.generate_test_report as gtr_module
from tools.generate_test_report import generate_report
from tools.telemetry_logger import log_run


def _pdf_text(path):
    doc = fitz.open(path)
    text = "\n".join(page.get_text() for page in doc)
    doc.close()
    return text


def test_generate_report_does_not_cross_contaminate_photos_between_same_timestamp_rows(
        tmp_path, monkeypatch):
    """Regression test for the real bug found 2026-07-31: mission2's 3 legs get judged
    in one tight loop with no meaningful delay, so they always share an identical
    %Y-%m-%dT%H:%M:%S timestamp — find_run_photos()'s ±180s time-window match then
    returned EVERY leg's photos under EVERY scenario's PDF
    section. The `photos` telemetry column (this row's own exact list) fixes this.
    Deliberately does NOT stub find_run_photos — proves the real column-based path is
    what's used, not the time-window fallback. Two log_run() calls back-to-back land
    in the same wall-clock second in practice (1-second timestamp resolution),
    reproducing the real trigger without needing to force it artificially.
    A picture has no text to search for, so each photo is drawn as its file name."""
    import json
    import os

    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph

    monkeypatch.setattr(
        gtr_module, 'RLImage',
        lambda path, **kwargs: Paragraph(f'PHOTO {os.path.basename(path)}',
                                         getSampleStyleSheet()['Normal']))

    db = str(tmp_path / "t.db")
    yellow_photo = str(tmp_path / "mission2_reaction_yellow_1.png")
    red_photo = str(tmp_path / "mission2_reaction_red_1.png")
    Image.new('RGB', (4, 4)).save(yellow_photo)
    Image.new('RGB', (4, 4)).save(red_photo)

    log_run('mission2_yellow', steps=1, final_x=0.0, final_y=0.0, result='PASS',
            step_log=[], db_path=db, runner_type='local', sim_engine='gazebo',
            photos=json.dumps([yellow_photo]))
    log_run('mission2_red', steps=1, final_x=0.0, final_y=0.0, result='PASS',
            step_log=[], db_path=db, runner_type='local', sim_engine='gazebo',
            photos=json.dumps([red_photo]))
    out_path = generate_report(
        'local', ['mission2_yellow', 'mission2_red'], db_path=db,
        output_path=str(tmp_path / "report.pdf"),
    )

    text = _pdf_text(out_path)
    # The page's first line also lists every scenario, so cut at each row's own
    # heading: the last mention of the scenario's name.
    yellow_start = text.rindex('mission2_yellow')
    red_section_start = text.rindex('mission2_red')
    assert yellow_start < red_section_start
    yellow_section = text[yellow_start:red_section_start]
    red_section = text[red_section_start:]
    assert yellow_section.count('PHOTO mission2_reaction_yellow_1.png') == 1
    assert 'mission2_reaction_red_1.png' not in yellow_section
    assert red_section.count('PHOTO mission2_reaction_red_1.png') == 1
    assert 'mission2_reaction_yellow_1.png' not in red_section


def test_row_photos_prefers_stored_column_over_time_window(monkeypatch):
    from tools.generate_test_report import _row_photos
    monkeypatch.setattr(gtr_module, 'find_run_photos',
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError('must not fall back when photos column is set')))
    row = {'photos': '["/tmp/a.png", "/tmp/b.png"]', 'timestamp': '2026-07-31T08:00:00'}
    assert _row_photos(row) == ['/tmp/a.png', '/tmp/b.png']


def test_row_photos_falls_back_to_time_window_when_column_empty(monkeypatch):
    from tools.generate_test_report import _row_photos
    monkeypatch.setattr(gtr_module, 'find_run_photos', lambda ts, photo_dir: ['/tmp/fallback.png'])
    row = {'photos': None, 'timestamp': '2026-07-31T08:00:00'}
    assert _row_photos(row) == ['/tmp/fallback.png']
