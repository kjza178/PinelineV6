"""Cỡ chữ phụ đề khi render (2026-12-07): Cài đặt → Hình ảnh → «Cỡ chữ phụ đề» (batch opt sub_size)."""
from __future__ import annotations

import re
import types

import pytest

import core.batch_config as bc
from core import job_opts
from engines import render


def test_coerce_clamps_and_defaults():
    assert bc.DEFAULTS["sub_size"] == 1.0
    assert bc._coerce("sub_size", "0.85") == 0.85
    assert bc._coerce("sub_size", 0.1) == bc.SUB_SIZE_MIN
    assert bc._coerce("sub_size", 9) == bc.SUB_SIZE_MAX
    assert bc._coerce("sub_size", "abc") == 1.0


def test_job_opts_normalize_and_pin():
    o = job_opts.normalize({**bc.DEFAULTS, "sub_size": "0.8"})
    assert o["sub_size"] == 0.8
    assert job_opts.pin_subset(o)["sub_size"] == 0.8
    assert job_opts.normalize({})["sub_size"] == 1.0


def _m(data):
    return types.SimpleNamespace(data=data)


def test_job_sub_scale_order(monkeypatch):
    monkeypatch.setattr(bc, "load", lambda: {**bc.DEFAULTS, "sub_size": 0.9})
    assert render._job_sub_scale(_m({"queue_opts": {"sub_size": 0.7}, "opts": {"sub_size": 1.2}})) == 0.7
    assert render._job_sub_scale(_m({"opts": {"sub_size": 1.2}})) == 1.2
    assert render._job_sub_scale(_m({})) == 0.9                 # job cũ chưa ghim → Cài đặt chung
    monkeypatch.setattr(bc, "load", lambda: (_ for _ in ()).throw(OSError("hỏng")))
    assert render._job_sub_scale(_m({})) == 1.0


@pytest.mark.parametrize("scale,expect", [(1.0, 54), (0.8, 43), (1.2, 64)])
def test_filter_font_size_scaled(tmp_path, monkeypatch, scale, expect):
    monkeypatch.setattr(render, "cfg", lambda k, d=None: d)       # mặc định: SUB_FONT_SIZE 36
    srt = tmp_path / "sub.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nxin chào\n", encoding="utf-8")
    vf, _ = render.build_video_filter(1920, 1080, 1.0, [], srt, False, motion=False, lut=False, grain="off",
                                      brand=False, frame="off", sub_scale=scale)
    assert int(re.search(r"FontSize=(\d+)", vf).group(1)) == expect


@pytest.mark.parametrize("W,H,expect,wrap", [(1920, 1080, 54, 2), (1280, 720, 36, 2), (1080, 1920, 54, 0),
                                             (720, 1280, 36, 0)])
def test_portrait_scales_by_short_side_and_wraps(tmp_path, monkeypatch, W, H, expect, wrap):
    """Phim dọc 1080×1920 trước bị nhân theo chiều cao (36 → 96px, tràn khung); nay theo cạnh ngắn + tự xuống dòng."""
    monkeypatch.setattr(render, "cfg", lambda k, d=None: d)
    srt = tmp_path / "sub.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\ntiếp xúc với thân phận\n", encoding="utf-8")
    vf, _ = render.build_video_filter(W, H, 1.0, [], srt, False, motion=False, lut=False, grain="off",
                                      brand=False, frame="off")
    assert int(re.search(r"FontSize=(\d+)", vf).group(1)) == expect
    assert f"WrapStyle={wrap}" in vf
