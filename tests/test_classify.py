from unittest.mock import patch

import pytest

from meridian_x.classify import (
    _normalize_name,
    classify_by_actress_lookup,
    classify_filename,
    classify_filename_with_metadata,
    classify_folder,
    compute_exclude_folders,
    get_artist_folders,
    get_studio_mappings,
)
from meridian_x.core import load_config


def test_normalize_name():
    assert _normalize_name("Dakota.Doll") == "dakotadoll"
    assert _normalize_name("dakota_doll") == "dakotadoll"
    assert _normalize_name("Dakota Doll") == "dakotadoll"
    assert _normalize_name("ohmyholes.25.02.13.dakota.doll.mp4") == "ohmyholes250213dakotadollmp4"

def test_classify_filename_with_normalized_artist():
    config = {
        "classify": {
            "artist_folders": ["Dakota Doll"],
            "studio_folders": ["Vixen"]
        }
    }
    assert classify_filename("ohmyholes.25.02.13.dakota.doll.mp4", config) == "Actors/Dakota Doll"
    assert classify_filename("dakota_doll_scene_01.mp4", config) == "Actors/Dakota Doll"
    assert classify_filename("Vixen.24.01.01.random.scene.mp4", config) == "Vixen"
    assert classify_filename("GVH-864.mp4", config) == "JPN"
    assert classify_filename("FC2-PPV-4930952.mp4", config) == "FC2"
    assert classify_filename("random_western_file.mp4", config) == "West"

def test_classify_folder_with_normalized_artist():
    config = {
        "classify": {
            "artist_folders": ["Dakota Doll"],
            "studio_folders": ["Vixen"]
        }
    }
    assert classify_folder("dakota.doll.collection", config) == "Actors/Dakota Doll"
    assert classify_folder("vixen.studio.pack", config) == "Vixen"

@pytest.fixture
def seeded_db_config(tmp_path):
    from meridian_x.db import MeridianDB

    db_file = tmp_path / "meridian.db"
    db = MeridianDB(db_file)
    db.migrate_classify_config({
        "artists": {
            "WEST": ["Dakota Doll", "Kubera Fortuna"],
            "JPN": [
                "MINAMO", "Rena Miyashita", "Rima Arai", "Umi Yatsugake",
                "Hazuki Sano", "Iroha Hakata", "Niko Kawagoe", "Yuna Hinata",
                "Nia Shirahana", "Mikuru Hinagata",
            ],
        },
        "artist_aliases": {
            "Niko Kawagoe": ["川越にこ"],
            "Rena Miyashita": ["宮下玲奈"],
        },
        "studios": {
            "WEST": {
                "Vixen": ["vixen", "tushy", "blacked", "slayed", "deeper"],
                "Wowgirls": ["wowgirls", "ultrafilms"],
                "MetArt": ["metart", "metartx", "sexart", "vivthomas", "thelifeerotic"],
                "ExxxtraSmall": ["exxxtrasmall"],
                "SinfulXXX": ["sinfulxxx"],
                "BackdoorPOV": ["backdoorpov", "backdoor-pov"],
            },
            "JPN": {
                "Moodyz": ["moodyz"],
            },
        },
    })
    return {"db_path": str(db_file), "classify": {"video_extensions": [".mp4"]}}


def test_dakota_doll_in_settings(seeded_db_config):
    assert "Dakota Doll" in get_artist_folders(seeded_db_config)


def test_exxxtrasmall_studio_classification(seeded_db_config):
    filename = "ExxxtraSmall.26.07.18.Random.Girl.XXX.1080p.MP4-WRB[XC].mp4"
    assert "ExxxtraSmall" in get_studio_mappings(seeded_db_config)
    assert classify_filename(filename, seeded_db_config) == "ExxxtraSmall"


def test_sinfulxxx_studio_classification(seeded_db_config):
    filename = "SinfulXXX.26.08.14.Girl.On.Girl.XXX.1080p.MP4-WRB.mp4"
    assert "SinfulXXX" in get_studio_mappings(seeded_db_config)
    assert classify_filename(filename, seeded_db_config) == "SinfulXXX"


def test_backdoorpov_studio_classification(seeded_db_config):
    filename = "BackdoorPOV.26.09.25.Random.Girl.XXX.1080p.mp4"
    assert "BackdoorPOV" in get_studio_mappings(seeded_db_config)
    assert classify_filename(filename, seeded_db_config) == "BackdoorPOV"


def test_slayed_maps_to_vixen_group(seeded_db_config):
    filename = "Slayed.26.08.20.Girl.Name.XXX.1080p.MP4-WRB.mp4"
    assert "Slayed" not in get_studio_mappings(seeded_db_config)
    assert "slayed" in get_studio_mappings(seeded_db_config)["Vixen"]
    assert classify_filename(filename, seeded_db_config) == "Vixen"


def test_ultrafilms_maps_to_wowgirls_group(seeded_db_config):
    filename = "UltraFilms.26.08.20.Girl.Name.XXX.1080p.MP4-WRB.mp4"
    assert "UltraFilms" not in get_studio_mappings(seeded_db_config)
    assert "ultrafilms" in get_studio_mappings(seeded_db_config)["Wowgirls"]
    assert classify_filename(filename, seeded_db_config) == "Wowgirls"


def test_metart_network_consolidation(seeded_db_config):
    studio_map = get_studio_mappings(seeded_db_config)
    assert "MetArt" in studio_map
    assert "TheLifeErotic" not in studio_map
    assert "MetArtX" not in studio_map

    for sample in [
        "SexArt.26.09.01.Romantic.Scene.1080p.mp4",
        "VivThomas.26.08.15.Sensual.Girls.1080p.mp4",
        "TheLifeErotic.26.07.20.Artistic.1080p.mp4",
        "MetArtX.26.06.10.Explicit.FHD.mp4",
        "MetArt.26.05.01.Classic.Beauty.1080p.mp4",
    ]:
        assert classify_filename(sample, seeded_db_config) == "MetArt"


def test_japanese_artists_classification(seeded_db_config):
    artists = [
        "MINAMO", "Rena Miyashita", "Rima Arai", "Umi Yatsugake",
        "Hazuki Sano", "Iroha Hakata", "Niko Kawagoe", "Yuna Hinata", "Nia Shirahana", "Mikuru Hinagata"
    ]
    for artist in artists:
        assert artist in get_artist_folders(seeded_db_config)
    assert classify_filename("MINAMO_special_01.mp4", seeded_db_config) == "Actors/MINAMO"
    assert classify_filename("川越にこ_01.mp4", seeded_db_config) == "Actors/Niko Kawagoe"


def test_settings_example_excludes_db_managed_keys():
    from pathlib import Path

    config = load_config("config/settings.json.example")
    classify = config.get("classify", {})
    assert "artists" not in classify
    assert "artist_aliases" not in classify
    assert "studios" not in classify

    doc_text = Path("docs/okf/reference/configuration.md").read_text(encoding="utf-8")
    for line in doc_text.splitlines():
        if line.startswith("| `classify` |"):
            assert "`artists`" not in line
            assert "`artist_aliases`" not in line
            assert "`studios`" not in line

def test_classify_by_actress_lookup():
    config = {
        "classify": {
            "artist_folders": ["MINAMO"]
        }
    }
    assert classify_by_actress_lookup("FNS-237.mp4", config, ["MINAMO"]) == "Actors/MINAMO"
    assert classify_by_actress_lookup("ABF-364.mp4", config, ["Unknown"]) is None
    assert classify_by_actress_lookup("ABF-364.mp4", config, ["MINAMOTO"]) is None


def test_structured_artists_and_studios_classification():
    config = {
        "classify": {
            "artists": {
                "WEST": ["Dakota Doll", "Molli Little"],
                "JPN": ["MINAMO"]
            },
            "studios": {
                "WEST": {
                    "Vixen": ["vixen", "tushy", "blacked"],
                    "TeamSkeet": ["teamskeet", "tiny4k"]
                }
            }
        }
    }
    # Artist priority
    assert classify_filename("ExxxtraSmall.Dakota.Doll.mp4", config) == "Actors/Dakota Doll"
    # Studio alias matching
    assert classify_filename("tushy.26.07.18.Remi.Raw.mp4", config) == "Vixen"
    assert classify_filename("tiny4k.26.07.18.mp4", config) == "TeamSkeet"


class TestComputeExcludeFolders:
    """compute_exclude_folders: 폴더 분류 제외 집합 (분류 목적지 보호)."""

    def test_includes_actors_container(self):
        """회귀: Actors/ 컨테이너 자체가 분류 대상 폴더로 재분류되면 안 된다."""
        config = {"classify": {}, "genres": {}}
        assert "Actors" in compute_exclude_folders(config)

    def test_full_set_from_dict_config(self):
        config = {
            "classify": {
                "artists": {"WEST": ["Dakota Doll"], "JPN": ["MINAMO"]},
                "studios": {"WEST": {"Vixen": ["vixen", "tushy"]}, "JPN": {}},
            },
            "genres": {"Anime": {"keywords": [], "prefixes": []}},
        }
        exclude = set(compute_exclude_folders(config))
        assert {
            "Actors", "JPN", "FC2", "West",
            "Dakota Doll", "MINAMO", "Vixen", "Anime",
        } <= exclude

@patch("meridian_x.classify.get_jav_metadata")
def test_classify_filename_with_metadata_actress(mock_get_meta):
    mock_get_meta.return_value = {
        "code": "SONE-446",
        "actresses": ["MINAMO"],
        "makers": ["S1 NO.1 STYLE"],
        "genres": [],
        "source": "web_db",
    }

    config = {
        "classify": {
            "artists": {"WEST": [], "JPN": ["MINAMO"]},
            "studios": {"WEST": {}, "JPN": {}},
        }
    }

    dest = classify_filename_with_metadata("SONE-446.mp4", config)
    assert dest == "Actors/MINAMO"


@patch("meridian_x.classify.get_jav_metadata")
def test_classify_filename_with_metadata_maker_fallback(mock_get_meta):
    mock_get_meta.return_value = {
        "code": "SONE-446",
        "actresses": [],
        "makers": ["S1 NO.1 STYLE"],
        "genres": [],
        "source": "web_db",
    }

    config = {
        "classify": {
            "artists": {"WEST": [], "JPN": []},
            "studios": {"WEST": {}, "JPN": {"S1 NO.1 STYLE": ["s1"]}},
        }
    }

    dest = classify_filename_with_metadata("SONE-446.mp4", config)
    assert dest == "S1 NO.1 STYLE"


@patch("meridian_x.classify.get_jav_metadata")
def test_classify_filename_with_metadata_explicit_config_priority(mock_get_meta):
    config = {
        "classify": {
            "artist_folders": ["Dakota Doll"],
            "studio_folders": []
        }
    }

    dest = classify_filename_with_metadata("dakota_doll_scene.mp4", config)
    assert dest == "Actors/Dakota Doll"
    mock_get_meta.assert_not_called()


@patch("meridian_x.classify.get_jav_metadata")
def test_classify_filename_with_metadata_no_lookup(mock_get_meta):
    config = {
        "classify": {
            "artists": {"WEST": [], "JPN": []},
            "studios": {"WEST": {}, "JPN": {}},
        }
    }

    dest = classify_filename_with_metadata("SONE-446.mp4", config, use_metadata=False)
    assert dest == "JPN"
    mock_get_meta.assert_not_called()


@patch("meridian_x.classify.get_west_metadata")
@patch("meridian_x.classify.get_jav_metadata")
def test_classify_filename_with_metadata_west_stashdb(mock_jav_meta, mock_west_meta):
    mock_jav_meta.return_value = {"actresses": [], "makers": []}
    mock_west_meta.return_value = {
        "query_term": "Lily Love",
        "performers": ["Lily Love"],
        "studio": "Vixen",
        "tags": [],
        "source": "stashdb",
    }

    config = {
        "classify": {
            "artists": {"WEST": ["Lily Love"], "JPN": []},
            "studios": {"WEST": {}, "JPN": {}},
        }
    }

    dest = classify_filename_with_metadata("Lily.Love.Sample.mp4", config)
    assert dest == "Actors/Lily Love"


@patch("meridian_x.classify.get_west_metadata")
def test_classify_filename_with_metadata_west_studio_fallback(mock_west_meta):
    mock_west_meta.return_value = {
        "query_term": "Random Scene",
        "performers": [],
        "studio": "Vixen",
        "tags": [],
        "source": "stashdb",
    }

    config = {
        "classify": {
            "artists": {"WEST": [], "JPN": []},
            "studios": {"WEST": {"Vixen": ["vixen"]}, "JPN": {}},
        }
    }

    dest = classify_filename_with_metadata("Random.Scene.mp4", config)
    assert dest == "Vixen"


@patch("meridian_x.classify.get_west_metadata")
def test_classify_filename_with_metadata_west_no_lookup(mock_west_meta):
    config = {
        "classify": {
            "artists": {"WEST": [], "JPN": []},
            "studios": {"WEST": {}, "JPN": {}},
        }
    }

    dest = classify_filename_with_metadata("Lily.Love.Sample.mp4", config, use_metadata=False)
    assert dest == "West"
    mock_west_meta.assert_not_called()


def test_clean_prefix_stripped_for_jpn_pattern():
    """clean_prefixes가 붙은 파일명도 JPN으로 정확히 분류해야 함."""
    config = {
        "classify": {
            "artist_folders": [],
            "clean_prefixes": ["hhd800.com@", "4k688.com@", "gg5.co@"],
            "studio_folders": []
        }
    }
    # 4k688 접두사 붙어도 JPN → West로 잘못 가면 안 됨
    assert classify_filename("4k688.com@BASJ-047.mp4", config) == "JPN"
    assert classify_filename("4k688.com@NGHJ-071.mp4", config) == "JPN"
    # hhd800도 동일
    assert classify_filename("hhd800.com@START-551.mp4", config) == "JPN"
    # gg5.co 접두사 및 _UNC 언더스코어 구분자 지원
    assert classify_filename("gg5.co@START-302_UNC.mp4", config) == "JPN"
    assert classify_filename("START-302_UNC.mp4", config) == "JPN"
    # 접두사 없으면 기존 동작 그대로
    assert classify_filename("BASJ-047.mp4", config) == "JPN"
    assert classify_filename("random_western_file.mp4", config) == "West"


def test_strict_metadata_classification_favorited_only(monkeypatch):
    config = {
        "classify": {
            "artists": {
                "JPN": ["MINAMO"],
                "WEST": ["Dakota Doll"]
            },
            "studios": {
                "JPN": {
                    "Moodyz": ["moodyz"]
                },
                "WEST": {
                    "Vixen": ["vixen"]
                }
            }
        }
    }

    # Mock get_jav_metadata for JPN tests
    def mock_get_jav_meta(code, cfg):
        if code == "SSIS-123":
            return {"actresses": ["MINAMO"], "makers": ["Moodyz"]}
        if code == "SSIS-456":
            return {"actresses": ["Unknown Actress"], "makers": ["Moodyz"]}
        if code == "SSIS-789":
            return {"actresses": ["Unknown Actress"], "makers": ["Unknown Studio"]}
        return {}

    import meridian_x.classify
    monkeypatch.setattr(meridian_x.classify, "get_jav_metadata", mock_get_jav_meta)

    # 1. Favorited actress -> Actors/MINAMO
    assert classify_filename_with_metadata("SSIS-123.mp4", config) == "Actors/MINAMO"
    # 2. Unregistered actress + Registered studio -> Moodyz
    assert classify_filename_with_metadata("SSIS-456.mp4", config) == "Moodyz"
    # 3. Unregistered actress + Unregistered studio -> JPN
    assert classify_filename_with_metadata("SSIS-789.mp4", config) == "JPN"


def test_classify_ssh_calls_run_remote_ssh():
    from unittest.mock import patch
    import subprocess
    import meridian_x.classify as classify_mod

    remote = {"host": "nas.host", "user": "media", "path": "/p"}
    with patch("meridian_x.classify.run_remote_ssh") as mock_run_ssh:
        mock_run_ssh.return_value = subprocess.CompletedProcess(
            args=["ssh"], returncode=0, stdout="files\n", stderr=""
        )
        ok, output = classify_mod._ssh(remote, "ls -la")
        assert ok is True
        assert output == "files\n"
        mock_run_ssh.assert_called_once_with(
            host="nas.host",
            command="ls -la",
            user="media",
            timeout=60,
        )


def test_artist_aliases_normalization():
    config = {
        "classify": {
            "artists": {"JPN": ["Rena Miyashita"]},
            "artist_aliases": {"Rena Miyashita": ["宮下玲奈"]},
        }
    }
    assert classify_filename("MIDA-559.宮下玲奈.mp4", config) == "Actors/Rena Miyashita"
    assert classify_folder("宮下玲奈.collection", config) == "Actors/Rena Miyashita"
    assert classify_by_actress_lookup("MIDA-559.mp4", config, actresses=["宮下玲奈"]) == "Actors/Rena Miyashita"


def test_list_folders_script_skips_empty_and_undersized_folders(tmp_path):
    """유효 영상(min_size_mb 초과)이 없는 빈 폴더·0바이트·소용량 폴더는 분류 대상에서 제외된다."""
    import subprocess
    from meridian_x.classify import _build_list_folders_script

    # 1. 빈 폴더
    (tmp_path / "fc2-ppv-empty").mkdir()

    # 2. 0바이트 mp4 + nfo만 있는 폴더
    stub_dir = tmp_path / "clubsweethearts.stub"
    stub_dir.mkdir()
    (stub_dir / "video.mp4").write_bytes(b"")
    (stub_dir / "info.nfo").write_text("nfo")

    # 3. min_size_mb(1MB) 미만 소용량 mp4 폴더
    small_dir = tmp_path / "metartx.small"
    small_dir.mkdir()
    (small_dir / "video.mp4").write_bytes(b"x" * (512 * 1024))

    # 4. 유효 영상(2MB > 1MB) 폴더
    valid_dir = tmp_path / "metartx.valid"
    valid_dir.mkdir()
    (valid_dir / "video.mp4").write_bytes(b"x" * (2 * 1024 * 1024))

    script = _build_list_folders_script(str(tmp_path), video_extensions=(".mp4", ".mkv"), min_size_mb=1)
    res = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0
    assert res.stdout.splitlines() == ["metartx.valid"]


def test_list_folders_script_skips_zero_byte_when_min_size_zero(tmp_path):
    """min_size_mb=0이어도 0바이트 stub 영상만 있는 폴더는 제외된다."""
    import subprocess
    from meridian_x.classify import _build_list_folders_script

    stub_dir = tmp_path / "stub.only"
    stub_dir.mkdir()
    (stub_dir / "video.mp4").write_bytes(b"")

    valid_dir = tmp_path / "nonempty"
    valid_dir.mkdir()
    (valid_dir / "video.mp4").write_bytes(b"x")

    script = _build_list_folders_script(str(tmp_path), video_extensions=(".mp4",), min_size_mb=0)
    res = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0
    assert res.stdout.splitlines() == ["nonempty"]


def test_run_reclassifies_jpn_registered_actors_only(monkeypatch):
    """기본 classify.run()이 JPN/ 내 등록 배우만 Actors/로 이동하고 미등록 배우는 JPN/에 유지한다."""
    import meridian_x.classify as classify_mod

    config = {
        "remote": {"host": "nas.host", "user": "media", "path": "/data"},
        "classify": {
            "video_extensions": [".mp4"],
            "artists": {"JPN": ["Rena Miyashita", "Remu Suzumori"]},
            "artist_aliases": {"Rena Miyashita": ["宮下玲奈"]},
            "studios": {"JPN": {}},
        },
    }

    monkeypatch.setattr(classify_mod, "load_config", lambda: config)
    monkeypatch.setattr(classify_mod, "_list_files", lambda *a, **kw: [])
    monkeypatch.setattr(classify_mod, "_list_folders", lambda *a, **kw: [])

    def mock_ssh(remote, cmd):
        if 'find "/data/JPN"' in cmd:
            return True, "ABF-391.mp4\nMIDA-670.mp4\nSTART-625.mp4\n"
        return True, "MOVED"

    monkeypatch.setattr(classify_mod, "_ssh", mock_ssh)

    def mock_get_jav_meta(code, cfg):
        return {
            "ABF-391": {"actresses": ["Remu Suzumori"], "makers": []},
            "MIDA-670": {"actresses": ["宮下玲奈"], "makers": ["ムーディーズ"]},
            "START-625": {"actresses": ["七瀬温"], "makers": ["SOD"]},
        }.get(code, {})

    monkeypatch.setattr(classify_mod, "get_jav_metadata", mock_get_jav_meta)

    moved = []

    def mock_move_file(remote, filename, dest_folder, dry_run, src_subdir=None):
        moved.append((src_subdir, filename, dest_folder, dry_run))
        return "moved"

    monkeypatch.setattr(classify_mod, "_move_file", mock_move_file)

    classify_mod.run(dry_run=True, refresh=False)

    assert moved == [
        ("JPN", "ABF-391.mp4", "Actors/Remu Suzumori", True),
        ("JPN", "MIDA-670.mp4", "Actors/Rena Miyashita", True),
    ]


def test_db_backed_lookup_and_inline_isolation(tmp_path):
    from meridian_x.db import MeridianDB
    from meridian_x.core import score_taste
    from meridian_x.classify import (
        get_artist_folders,
        get_artist_aliases,
        get_studio_mappings,
        classify_filename,
    )

    db_file = tmp_path / "meridian.db"
    db = MeridianDB(db_file)
    db.add_favorite_actor("Kanna Seto", region="JPN", aliases=["瀬戸環奈"])
    db.save_studio("Vixen", region="WEST", aliases=["vixen", "tushy"])

    # 1. Config without inline keys reads from DB
    db_cfg = {"db_path": str(db_file), "classify": {"video_extensions": [".mp4"]}}
    assert get_artist_folders(db_cfg, region="JPN") == ["Kanna Seto"]
    assert get_artist_aliases(db_cfg, region="JPN") == {"Kanna Seto": ["瀬戸環奈"]}
    assert get_studio_mappings(db_cfg, region="WEST") == {"Vixen": ["vixen", "tushy"]}
    assert classify_filename("SNOS-461.瀬戸環奈.mp4", db_cfg) == "Actors/Kanna Seto"
    assert classify_filename("Tushy.26.11.15.Scene.mp4", db_cfg) == "Vixen"
    pts, reasons = score_taste({"title": "SNOS-461 瀬戸環奈 1080p"}, db_cfg)
    assert pts >= 30.0 and any("actor:Kanna Seto" in r for r in reasons)

    # 2. Config with explicit empty inline keys NEVER leaks from populated DB
    isolated_cfg = {
        "db_path": str(db_file),
        "classify": {
            "artists": {"WEST": [], "JPN": []},
            "studios": {"WEST": {}, "JPN": {}},
        },
    }
    assert get_artist_folders(isolated_cfg) == []
    assert get_artist_aliases(isolated_cfg) == {}
    assert get_studio_mappings(isolated_cfg) == {}
    assert classify_filename("Tushy.26.11.15.Scene.mp4", isolated_cfg) == "West"




