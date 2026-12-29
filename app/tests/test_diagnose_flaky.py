"""落ちたテストの切り分け（diagnose_flaky.py）。pytest の起動は差し替え、判定と読み取りを確かめる"""

import subprocess
import sys

import pytest

import diagnose_flaky as d

NODE = "tests/test_e2e.py::test_x"


def runner(*stages):
    """呼ばれるたびに、次の結果を返す。呼ばれた引数も残す"""
    calls, queue = [], list(stages)

    def run(args):
        calls.append(args)
        return queue.pop(0)

    run.calls = calls
    return run


OK, NG = (True, ""), (False, "assert 1 == 2")


@pytest.mark.parametrize(
    "results, label",
    [
        ([NG, NG, NG], d.FIXED),
        ([(False, "assert 174.0 == 176"), (False, "assert 175.0 == 176")], d.VARYING),
        ([OK, NG, OK], d.FLAKY),
    ],
)
def test_failures_when_run_alone_are_classified_without_more_stages(results, label):
    run = runner(results)
    got = d.diagnose(NODE, run, count=3, rounds=2)
    assert (got.label, got.stage, got.results) == (label, "単独", results)
    assert run.calls == [[NODE, "--count", "3"]]


def test_ports_and_temporary_folders_do_not_make_the_same_failure_look_different():
    a = (False, r"http://127.0.0.1:51234 <Page at 0x1aF> C:\Temp\pytest-of-u\pytest-3\test_x0")
    b = (False, r"http://127.0.0.1:60001 <Page at 0x2bC> C:\Temp\pytest-of-u\pytest-9\test_x1")
    assert d.diagnose(NODE, runner([a, b]), count=2, rounds=1).label == d.FIXED


def test_conditions_are_added_one_by_one_until_it_reproduces():
    run = runner([OK], [OK], [OK], [OK], [NG])
    got = d.diagnose(NODE, run, count=1, rounds=2)
    assert (got.label, got.stage) == (d.CONDITIONAL, "全体を -n 2")
    assert run.calls == [
        [NODE, "--count", "1"],
        ["tests/test_e2e.py"],
        ["tests/test_e2e.py"],
        ["-n", "2"],
        ["-n", "2"],
    ]


def test_passing_everywhere_is_unresolved_not_ok():
    run = runner([OK], [OK], [OK], [OK])
    got = d.diagnose(NODE, run, count=1, rounds=1)
    assert got.label == d.UNRESOLVED
    assert run.calls[-1] == [NODE, "--count", "1", "-n", "8"]


def test_a_run_without_the_target_test_is_an_error_not_a_pass():
    with pytest.raises(d.NotRun):
        d.diagnose(NODE, runner([]), count=1, rounds=1)


def test_results_are_read_from_a_real_pytest_report(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_s.py").write_text(
        "import pytest\n"
        "def test_a(): assert 1 == 2\n"
        "def test_ab(): pass\n"
        "@pytest.mark.parametrize('v', [1, 2])\n"
        "def test_p(v): pass\n"
        "def test_s(): pytest.skip('x')\n",
        encoding="utf-8",
    )
    xml = tmp_path / "r.xml"
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", f"--junitxml={xml}"], cwd=tmp_path, capture_output=True, check=False
    )

    [(passed, message)] = d.read_report(xml, "tests/test_s.py::test_a")
    assert not passed and "assert 1 == 2" in message
    assert d.read_report(xml, r"tests\test_s.py::test_p[2]") == [(True, "")]
    assert d.read_report(xml, "tests/test_s.py::test_s") == []
    with pytest.raises(d.NotRun):  # パラメータをまとめると、片方だけの失敗が flaky に見える
        d.read_report(xml, "tests/test_s.py::test_p")


@pytest.mark.parametrize(
    "name, base",
    [("test_x[3-30]", "test_x"), ("test_x[a-b-3-30]", "test_x[a-b]"), ("test_x[a]", "test_x[a]")],
)
def test_the_repeat_number_is_removed_from_names(name, base):
    assert d.base_name(name) == base
