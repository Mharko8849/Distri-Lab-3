"""Controles aritméticos del evaluador y casos de deriva."""
from experiments.security.detection import metrics


def test_confusion_matrix():
    assert metrics({1, 2, 3}, {1, 2, 4}, set(range(1, 9))) == dict(
        tp=2, fp=1, fn=1, tn=4, tpr=2/3, fpr=.2)
    assert metrics(set(), set(), set())["fpr"] == "N/A"
    assert metrics(set(), set(), {1})["tpr"] == "N/A"
