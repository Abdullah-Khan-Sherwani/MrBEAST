"""`make mock` end to end on a small run: kill + resume, cache hit, reproducibility, metric ranges."""

import mock_run


def test_mock_run_passes_its_invariants(capsys):
    code = mock_run.main(["--seed", "0", "--n", "3"])
    assert code == 0, capsys.readouterr().out
