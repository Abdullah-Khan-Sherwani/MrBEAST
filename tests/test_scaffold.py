from importlib.metadata import version

import agentdojo

import memoryguard


def test_package_and_pinned_agentdojo_import():
    assert memoryguard.__doc__
    assert agentdojo is not None
    assert version("agentdojo") == "0.1.35"
