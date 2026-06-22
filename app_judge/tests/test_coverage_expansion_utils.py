import csv
import json
import builtins
from pathlib import Path

import pytest

from app_judge.utils import csv_export, file_operations, helpers, security


def test_csv_export_writes_quality_comparison_and_accessibility_files(tmp_path):
    quality_path = tmp_path / "quality.csv"
    comparison_path = tmp_path / "comparison.csv"
    accessibility_path = tmp_path / "accessibility.csv"

    assert csv_export.export_quality_scores_csv([], str(quality_path)) is None
    written = csv_export.export_quality_scores_csv([
        {
            "package": "com.demo",
            "category": "fitness",
            "scores": {
                "overall_score": 72,
                "quality_band": "Good",
                "model": "gpt-test",
                "metrics": {"visual_design": {"score": 80}, "overall_ux": 70},
            },
        }
    ], str(quality_path))
    assert written == str(quality_path)
    rows = list(csv.DictReader(quality_path.open(encoding="utf-8")))
    assert rows[0]["visual_design_score"] == "80"
    assert rows[0]["overall_ux_score"] == "70"

    written = csv_export.export_comparison_csv(
        {"com.a": {"overall_score": 4.5, "category": "tools", "dimensions": {"accessibility": {"score": 55}}}},
        {"com.a": {"play_store_rating": 4.0}, "com.b": {"rating": 3.5}},
        str(comparison_path),
    )
    assert written == str(comparison_path)
    assert "difference" in comparison_path.read_text(encoding="utf-8")

    assert csv_export.export_accessibility_csv([], str(accessibility_path)) is None
    written = csv_export.export_accessibility_csv([
        {
            "package": "com.a",
            "wcag_pass_rate": 0.8,
            "mean_contrast_ratio": 4.7,
            "accessibility_score": 71,
            "screens_analysed": 3,
        }
    ], str(accessibility_path))
    assert written == str(accessibility_path)
    assert "com.a" in accessibility_path.read_text(encoding="utf-8")


def test_file_operations_cover_safe_read_write_copy_move_delete_and_listing(tmp_path):
    nested = tmp_path / "nested"
    assert file_operations.ensure_directory_exists(str(nested)) is True

    css_path = nested / "style.css"
    html_path = nested / "index.html"
    file_operations.write_css_file("body{}", str(css_path))
    file_operations.write_html_file("<html></html>", str(html_path))
    assert css_path.read_text() == "body{}"
    assert html_path.read_text(encoding="utf-8") == "<html></html>"

    json_path = nested / "data.json"
    assert file_operations.write_json_file(str(json_path), {"a": 1}) is True
    assert file_operations.read_json_file(str(json_path)) == {"a": 1}
    assert file_operations.read_json_file(str(nested / "missing.json")) is None

    xml_path = nested / "view.xml"
    assert file_operations.safe_file_write(str(xml_path), "<root/>") is True
    assert file_operations.read_xml_file(str(xml_path)) == "<root/>"
    assert file_operations.safe_file_read(str(xml_path)) == "<root/>"

    image_path = nested / "screen.png"
    image_path.write_bytes(b"png")
    assert file_operations.get_screenshot_paths(str(nested)) == [str(image_path)]
    assert file_operations.get_relative_path(str(image_path), str(tmp_path)) == str(Path("nested") / "screen.png")
    assert file_operations.validate_file_path("safe/name.png") is True
    assert file_operations.validate_file_path("../unsafe") is False
    assert file_operations.get_file_extension("screen.PNG") == ".PNG"

    copied = tmp_path / "copied.png"
    moved = tmp_path / "moved.png"
    assert file_operations.copy_file_safe(str(image_path), str(copied)) is True
    assert file_operations.move_file_safe(str(copied), str(moved)) is True
    assert file_operations.delete_file_safe(str(moved)) is True

    assert str(css_path) in file_operations.list_files_in_directory(str(tmp_path), ".css", recursive=True)
    assert file_operations.get_file_size(str(css_path)) > 0
    assert file_operations.get_file_modified_time(str(css_path)) is not None
    temp_file = file_operations.create_temp_file(suffix=".tmp", prefix="appjudge-")
    assert Path(temp_file).exists()
    file_operations.cleanup_temp_files([temp_file])
    assert not Path(temp_file).exists()


def test_helper_and_security_edge_cases(tmp_path):
    assert helpers.ensure_dir_exists(str(tmp_path / "made")) is True
    assert helpers.sanitize_filename("a/b:c?.txt") == "a_b_c_.txt"
    assert helpers.pluralize(1, "issue") == "issue"
    assert helpers.pluralize(2, "issue") == "issues"
    assert helpers.format_duration(65) == "1m 5s"
    assert helpers.format_percentage(0.1234, 1) == "12.3%"
    assert helpers.truncate_string("abcdef", 4) == "a..."
    assert helpers.get_color_name("#ff0000") == "Red"
    assert helpers.calculate_average([1, 2, 3]) == 2
    assert helpers.merge_dictionaries({"a": {"b": 1}}, {"a": {"c": 2}}, deep=True) == {"a": {"b": 1, "c": 2}}
    assert helpers.flatten_list([[1, 2], [3]]) == [1, 2, 3]
    assert helpers.unique_list_preserving_order(["a", "b", "a"]) == ["a", "b"]
    assert helpers.safe_division(1, 0, default=-1) == -1
    assert helpers.clamp_value(12, 0, 10) == 10
    assert helpers.is_valid_url("https://example.com/path") is True
    assert helpers.extract_domain_from_url("https://example.com/path") == "example.com"
    assert helpers.format_file_size(1536) == "1.5 KB"
    assert helpers.generate_unique_id(6, prefix="id_").startswith("id_")
    assert helpers.parse_boolean("yes") is True
    assert helpers.parse_boolean("0") is False

    data = {"a": {"b": None, "c": 2}, "d": None}
    assert helpers.deep_get(data, "a.c") == 2
    helpers.deep_set(data, "a.e", 5)
    assert data["a"]["e"] == 5
    assert helpers.remove_none_values(data, deep=True) == {"a": {"c": 2, "e": 5}}

    base = tmp_path / "base"
    base.mkdir()
    assert security.sanitize_path("sub/file.txt", str(base)).startswith(str(base))
    with pytest.raises(ValueError):
        security.sanitize_path("../escape.txt", str(base))
    assert security.escape_html("<x>") == "&lt;x&gt;"
    assert security.sanitize_filename("../bad:name?.txt") == "bad_name_.txt"
    assert security.validate_api_key("sk-" + "a" * 30) is True
    assert security.validate_api_key("YOUR_API_KEY") is False
    assert security.redact_api_key("sk-" + "a" * 20, visible_chars=4).startswith("sk-a")


def test_more_file_operation_and_helper_branches(monkeypatch, tmp_path):
    missing = tmp_path / "missing"
    assert file_operations.get_screenshot_paths(str(missing)) == []
    assert file_operations.list_files_in_directory(str(missing)) == []
    assert file_operations.copy_file_safe(str(missing / "x"), str(tmp_path / "copy")) is False
    assert file_operations.move_file_safe(str(missing / "x"), str(tmp_path / "move")) is False
    assert file_operations.safe_file_read(str(missing / "x")) is None
    assert file_operations.read_xml_file(str(missing / "x.xml")) is None
    assert file_operations.get_file_size(str(missing / "x")) == -1
    assert file_operations.get_file_modified_time(str(missing / "x")) is None
    assert file_operations.validate_file_path(None) is False
    assert file_operations.validate_file_path("bad\0path") is False
    assert file_operations.validate_file_path("a" * 260) is False

    source = tmp_path / "source.css"
    source.write_text("body{}", encoding="utf-8")
    copied = file_operations.copy_resource_files(
        [(str(source), "css/source.css"), (str(tmp_path / "missing.css"), "css/missing.css")],
        str(tmp_path / "out"),
    )
    assert copied["source"] == "css/source.css"
    prepared = file_operations.prepare_report_resources(str(tmp_path / "report"))
    assert Path(prepared["css_dir"]).exists()
    assert Path(prepared["img_dir"]).exists()

    assert helpers.load_json_file(str(tmp_path / "no.json")) is None
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{bad", encoding="utf-8")
    assert helpers.load_json_file(str(bad_json)) is None
    good_json = tmp_path / "good.json"
    assert helpers.save_json_file({"a": 1}, str(good_json)) is True
    assert helpers.load_json_file(str(good_json)) == {"a": 1}
    assert helpers.save_json_file({"bad": object()}, str(tmp_path / "bad_save.json")) is False

    assert helpers.format_timestamp(None) == "N/A"
    assert helpers.format_timestamp(0).startswith("1970")
    assert helpers.format_timestamp("not-a-date") == "N/A"
    assert helpers.format_duration(-3661) == "-1h 1m 1s"
    assert helpers.format_duration(90061) == "1d 1h 1m 1s"
    assert helpers.format_percentage("bad") == "N/A"
    assert helpers.truncate_string("abcdef", 2) == "..."
    assert helpers.get_color_name("#010101") == "Black"
    assert helpers.get_color_name("bad") == "Unknown"
    assert helpers.calculate_average([None, None]) == 0.0
    assert helpers.merge_dictionaries({"a": 1}, {"b": 2}, deep=False) == {"a": 1, "b": 2}
    assert helpers.flatten_list([1, [2, [3]]]) == [1, 2, 3]
    assert helpers.safe_division(6, 3) == 2
    assert helpers.is_valid_url("ftp://example.com") is False
    assert helpers.extract_domain_from_url("not a url") == ""
    assert helpers.format_file_size(-1536) == "-1.5 KB"
    assert helpers.parse_boolean(True) is True
    assert helpers.parse_boolean("off") is False
    assert helpers.deep_get([], "a", default="x") == "x"
    data = {}
    helpers.deep_set(data, "a.b.c", 3)
    assert data == {"a": {"b": {"c": 3}}}
    assert helpers.remove_none_values({"a": 1, "b": None}, deep=False) == {"a": 1}


def test_export_file_security_exception_branches(monkeypatch, tmp_path):
    original_open = builtins.open

    def raising_open(*args, **kwargs):
        raise OSError("synthetic open failure")

    monkeypatch.setattr(builtins, "open", raising_open)
    assert csv_export.export_quality_scores_csv([{"package": "x"}], str(tmp_path / "q.csv")) is None
    assert csv_export.export_comparison_csv({"x": {"overall_score": "bad"}}, {"x": {"rating": object()}}, str(tmp_path / "c.csv")) is None
    assert csv_export.export_accessibility_csv([{"package": "x"}], str(tmp_path / "a.csv")) is None
    assert file_operations.write_json_file(str(tmp_path / "bad.json"), {"a": 1}) is False
    assert file_operations.safe_file_write(str(tmp_path / "bad.txt"), "x") is False
    monkeypatch.setattr(builtins, "open", original_open)

    monkeypatch.setattr(file_operations.os, "makedirs", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("mkdir failed")))
    assert file_operations.ensure_directory_exists(str(tmp_path / "will_fail")) is False
    monkeypatch.setattr(file_operations.os.path, "exists", lambda path: True)
    monkeypatch.setattr(file_operations.shutil, "copy2", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("copy failed")))
    assert file_operations.copy_resource_files([(str(tmp_path / "source.css"), "css/source.css")], str(tmp_path / "out")) == {}
    assert file_operations.copy_file_safe(str(tmp_path / "source.css"), str(tmp_path / "dest.css")) is False
    monkeypatch.setattr(file_operations.shutil, "move", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("move failed")))
    assert file_operations.move_file_safe(str(tmp_path / "source.css"), str(tmp_path / "dest.css")) is False
    monkeypatch.setattr(file_operations.os, "remove", lambda path: (_ for _ in ()).throw(OSError("remove failed")))
    assert file_operations.delete_file_safe(str(tmp_path / "source.css")) is False
    file_operations.cleanup_temp_files([str(tmp_path / "source.css")])

    monkeypatch.setattr(file_operations.os.path, "relpath", lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("different drives")))
    assert file_operations.get_relative_path("C:/a", "D:/b") == "C:/a"

    class BadPath:
        def __bool__(self):
            return True

        def __contains__(self, item):
            raise RuntimeError("bad contains")

    assert file_operations.validate_file_path(BadPath()) is False

    base = tmp_path / "base"
    base.mkdir(exist_ok=True)
    assert security.sanitize_path(str(base / "file.txt"), str(base)) == str(base / "file.txt")
    assert security.escape_html(123) == "123"
    long_name = "a" * 300 + ".txt"
    assert len(security.sanitize_filename(long_name)) <= 255
    assert security.validate_api_key("short") is False
    assert security.validate_api_key("sk-" + "a" * 10 + "\n") is False
    assert security.redact_api_key("short", visible_chars=4) == "***"


def test_remaining_helper_branches(monkeypatch, tmp_path):
    monkeypatch.setattr(helpers.os.path, "exists", lambda path: False)
    monkeypatch.setattr(helpers.os, "makedirs", lambda path: (_ for _ in ()).throw(OSError("mkdir failed")))
    assert helpers.ensure_dir_exists(str(tmp_path / "bad_dir")) is False

    assert "_" in helpers.get_current_timestamp()
    bad_exists = tmp_path / "exists_bad.json"
    bad_exists.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(helpers.os.path, "exists", lambda path: True)
    original_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("read failed")))
    assert helpers.load_json_file(str(bad_exists)) is None
    monkeypatch.setattr(builtins, "open", original_open)

    monkeypatch.setattr(helpers, "ensure_dir_exists", lambda directory: False)
    assert helpers.save_json_file({"a": 1}, str(tmp_path / "nested" / "x.json")) is False
    monkeypatch.setattr(helpers, "ensure_dir_exists", lambda directory: True)
    monkeypatch.setattr(builtins, "open", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("write failed")))
    assert helpers.save_json_file({"a": 1}, str(tmp_path / "nested" / "x.json")) is False
    monkeypatch.setattr(builtins, "open", original_open)

    assert helpers.pluralize(2, "person", "people") == "people"
    assert helpers.format_timestamp(object()) == "N/A"
    assert helpers.format_duration(59) == "59s"
    assert helpers.format_percentage(None) == "N/A"
    assert helpers.truncate_string("abc", 5) == "abc"
    assert helpers.format_file_size(1024 ** 6).endswith("PB")

    class BadURL:
        def decode(self, *args, **kwargs):
            raise RuntimeError("bad url")

    assert helpers.is_valid_url(BadURL()) is False
    assert helpers.extract_domain_from_url(BadURL()) is None
    assert helpers.parse_boolean(123) is False
    assert helpers.deep_get({"a": {"b": 1}}, "a.x", default="missing") == "missing"
