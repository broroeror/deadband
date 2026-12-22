"""Razer mouse backend for Deadband (in progress).

First target: the Razer Basilisk V3 Pro (wired, and through its HyperSpeed
dongle). Razer mice take 90-byte HID feature reports on one of their
interfaces; every setting is a "command" with a class byte and an id byte,
and the top bit of the id says whether it reads (set) or writes (clear).

What's known about the protocol comes from public reverse-engineering:
razerqdhid by geezmolycos (MIT; Basilisk V3 and V3 Pro command docs) and the
report layout documented by the OpenRazer project. This package is our own
code written from those facts.

Status: READ-ONLY. Only `probe.py` exists so far, and `protocol.Link` refuses
any write command unless it was explicitly opened for writing. Nothing writes
to a Razer mouse until each kind of write has been checked on real hardware.
"""
