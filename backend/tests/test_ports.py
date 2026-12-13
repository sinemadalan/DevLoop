import os
from pathlib import Path
from stat import S_IWGRP, S_IWOTH, S_IWUSR
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import Artifact, Report, TestResult as Result, Version
from app.ports import DbPorts


pytestmark = pytest.mark.anyio


@pytest.fixture
async def ports(session_factory, settings, project, queued_run):
    return DbPorts(session_factory, settings.data_dir, queued_run, project["id"])


@pytest.mark.parametrize("path", ["../x.tsx", "/etc/x.tsx", "src/../x.tsx", "src\\x.tsx", "x.exe"])
async def test_source_paths_are_validated(ports, path):
    with pytest.raises(ValueError):
        ports.save_version({path: "data"}, {}, "invalid", None, round=0)
    assert not (ports.data_dir / "versions").exists()


async def test_rejects_symlink_storage_and_source(ports, tmp_path):
    external = tmp_path / "external"
    external.mkdir()
    temporary = ports.data_dir / "tmp"
    temporary.mkdir(parents=True)
    run_directory = temporary / ports.run_id
    run_directory.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="real directories"):
        ports.save_version({"safe.txt": "content"}, {}, "invalid", None, round=0)
    assert list(external.iterdir()) == []
    run_directory.unlink()

    version = ports.save_version({"safe.txt": "content"}, {}, "valid", None, round=0)
    source = ports.data_dir / "versions" / version.id / "src"
    source.chmod(0o755)
    (external / "outside.txt").write_text("outside")
    (source / "link.txt").symlink_to(external / "outside.txt")
    source.chmod(0o555)
    with pytest.raises(ValueError, match="symlinks"):
        ports.get_version(version.id)


@pytest.mark.parametrize(
    "files",
    [
        {"large.txt": "é" * (256 * 1024 + 1)},
        {f"{i}.txt": "" for i in range(201)},
        {f"{i}.txt": "x" * (512 * 1024) for i in range(11)},
    ],
)
async def test_source_limits(ports, files):
    with pytest.raises(ValueError, match="limit|200"):
        ports.save_version(files, {}, "invalid", None, round=0)


async def test_atomic_immutable_versions_and_diff(ports, session_factory):
    original_files = {"src/App.tsx": "old\n", "remove.txt": "remove\n"}
    next_files = {"src/App.tsx": "new\n", "new.txt": "added\n"}
    first = ports.save_version(original_files, {"name": "v1"}, "first", None, round=0)
    meta = {"affected_requirements": ["R5"], "deleted_paths": ["remove.txt"], "note": "correction"}
    second = ports.save_version(next_files, {"name": "v2"}, "second", first.id, round=1, meta=meta)
    assert (first.number, second.number) == (1, 2)
    assert ports.get_version(first.id).files == original_files
    assert ports.get_version(second.id).files == next_files

    with session_factory() as session:
        saved = session.get(Version, second.id)
        assert saved.status == "created"
        assert saved.round == 1
        assert saved.meta_json == meta
        assert saved.plan_json == {"name": "v2"}
        source = ports.data_dir / saved.source_dir
        paths = [source, *source.rglob("*")]
        assert all(not path.stat().st_mode & (S_IWUSR | S_IWGRP | S_IWOTH) for path in paths)
        if os.geteuid() != 0:
            with pytest.raises(PermissionError):
                (source / "src" / "App.tsx").write_text("overwrite")
        assert saved.diff_json["base_version_id"] == first.id
        assert saved.diff_json["added"] == ["new.txt"]
        assert saved.diff_json["modified"] == ["src/App.tsx"]
        assert saved.diff_json["deleted"] == ["remove.txt"]
        change = next(c["unified_diff"] for c in saved.diff_json["changes"] if c["path"] == "src/App.tsx")
        assert "-old\n+new\n" in change


async def test_report_persists_version_evidence(ports, session_factory):
    version = ports.save_version({"index.html": "<main/>"}, {}, "report source", None, round=0)
    artifact_id, check_id = str(uuid4()), str(uuid4())
    plan = {
        "pages": [], "components": [], "data": {}, "visual": {"observed": [], "decisions": []},
        "behavior": [], "assumptions": [], "requirements": [], "file_plan": ["index.html"],
    }
    report = {
        "version_id": version.id, "round": 0, "duration_ms": 10,
        "build": {"status": "passed", "logs": "Build finished."},
        "findings": [], "design_spec": plan,
        "test_plan": {"checks": [{"id": check_id, "requirement_id": "R1", "expected": "Pass"}]},
        "expectation_changes": [{
            "check_id": check_id, "requirement_id": "R1", "original_expected": "Old expectation",
            "new_expected": "Pass", "reason": "Clarified",
        }],
        "model_id": "test-model", "mode": "mock", "fix_rounds": 0,
        "artifacts": [{"id": artifact_id, "kind": "log", "path": "artifacts/build.txt"}],
        "checks": [{
            "id": check_id, "requirement_id": "R1", "expected": "Pass", "observed": "Pass",
            "status": "passed", "severity": "major", "evidence_ids": [artifact_id],
        }],
    }
    for _ in range(2):
        ports.save_report(version.id, report, [("build.txt", b"build logs", "log")])
    ports.set_version_status(version.id, "passed")
    with session_factory() as session:
        evidence = session.scalars(select(Artifact)).one()
        assert evidence.id == artifact_id
        assert evidence.path == Path("artifacts", f"{artifact_id}.txt").as_posix()
        assert (ports.data_dir / "versions" / version.id / evidence.path).read_bytes() == b"build logs"
        assert session.scalars(select(Result)).one().evidence_ids_json == [artifact_id]
        assert session.get(Report, version.id).report_json["artifacts"][0]["path"] == evidence.path
        saved = session.get(Report, version.id).report_json
        for field in ("test_plan", "expectation_changes", "model_id", "mode", "fix_rounds"):
            assert saved[field] == report[field]
        assert session.get(Version, version.id).status == "passed"


async def test_save_build_copies_dist_without_rewriting_the_source(ports, tmp_path):
    version = ports.save_version({"index.html": "<main/>"}, {}, "preview source", None, round=0)
    dist = tmp_path / "runner" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<main>Preview</main>")
    (dist / "assets" / "cover.png").write_bytes(b"\x89PNG\x00")
    version_dir = ports.data_dir / "versions" / version.id

    ports.save_build(version.id, str(dist))
    (dist / "index.html").write_text("Runner changed the temporary copy.")
    ports.save_build(version.id, str(dist))

    assert (version_dir / "dist" / "index.html").read_text() == "<main>Preview</main>"
    assert (version_dir / "dist" / "assets" / "cover.png").read_bytes() == b"\x89PNG\x00"
    assert (version_dir / "src" / "index.html").read_text() == "<main/>"
    published = version_dir / "dist"
    assert all(not path.stat().st_mode & (S_IWUSR | S_IWGRP | S_IWOTH)
               for path in [published, *published.rglob("*")])
    if os.geteuid() != 0:
        with pytest.raises(PermissionError):
            (published / "index.html").write_text("overwrite")


async def test_save_build_rejects_symlinks(ports, tmp_path):
    version = ports.save_version({"index.html": "<main/>"}, {}, "preview source", None, round=0)
    dist = tmp_path / "runner" / "dist"
    dist.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside build output")
    (dist / "unsafe.txt").symlink_to(outside)
    with pytest.raises(ValueError, match="regular files"):
        ports.save_build(version.id, str(dist))
    assert not (ports.data_dir / "versions" / version.id / "dist").exists()


@pytest.mark.parametrize("cause", ["missing index", "oversized", "parent segment"])
async def test_save_build_validates_index_size_and_path(ports, tmp_path, cause):
    version = ports.save_version({"index.html": "<main/>"}, {}, "build source", None, round=0)
    dist = tmp_path / "dist"
    dist.mkdir()
    if cause != "missing index":
        (dist / "index.html").write_text("<main>Preview</main>")
    if cause == "oversized":
        with (dist / "large.dat").open("wb") as file:
            file.truncate(50 * 1024 * 1024)
    location = tmp_path / "dist" / ".." / "dist" if cause == "parent segment" else dist
    with pytest.raises(ValueError, match=r"index.html|50 MB|\.\."):
        ports.save_build(version.id, str(location))
    assert not (ports.data_dir / "versions" / version.id / "dist").exists()


async def test_reports_of_each_round_reuse_planned_check_ids(ports, session_factory):
    check_id = str(uuid4())
    plan = {
        "pages": [], "components": [], "data": {}, "visual": {"observed": [], "decisions": []},
        "behavior": [], "assumptions": [], "requirements": [], "file_plan": ["index.html"],
    }
    versions = []
    for round_number, status in enumerate(("failed", "passed")):
        version = ports.save_version({"index.html": f"<main>{round_number}</main>"}, {}, "round", None, round=round_number)
        artifact_id = str(uuid4())
        ports.save_report(version.id, {
            "version_id": version.id, "round": round_number, "duration_ms": 10,
            "build": {"status": "passed", "logs": "Build finished."},
            "findings": [], "design_spec": plan,
            "test_plan": {"checks": [{"id": check_id, "requirement_id": "R1", "expected": "Pass"}]},
            "expectation_changes": [], "model_id": "test-model", "mode": "mock", "fix_rounds": round_number,
            "artifacts": [{"id": artifact_id, "kind": "log", "path": "artifacts/build.txt"}],
            "checks": [{
                "id": check_id, "requirement_id": "R1", "expected": "Pass", "observed": status,
                "status": status, "severity": "major", "evidence_ids": [artifact_id],
            }],
        }, [("build.txt", b"build logs", "log")])
        versions.append(version.id)

    with session_factory() as session:
        results = session.scalars(select(Result).order_by(Result.observed)).all()
        assert [(r.id, r.version_id, r.status) for r in results] == [
            (check_id, versions[0], "failed"), (check_id, versions[1], "passed"),
        ]
