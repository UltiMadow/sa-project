"""Fit additional local thresholds, Boolean guards and axes on the same cohort."""

from functools import partial
from .chc_screen import screen
from .chc_fit import cli


if __name__ == "__main__":
    cli(partial(screen,extended=True),"extended")
