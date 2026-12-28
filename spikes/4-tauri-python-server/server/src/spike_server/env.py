"""Stands in for an env process started by the server. Throwaway spike code."""

import time

from spike_server.lifetime import die_with_parent, freeze


def main(parent: int, frozen: bool, ready, stop) -> None:
    die_with_parent(parent)
    ready.set()
    if frozen:
        time.sleep(0.5)
        freeze()
    while not stop.wait(0.01):
        pass
