"""Glorious wireless mice (Model D Wireless and its family).

Status: tested on a Model D Wireless over the cable and the receiver:
reading every setting, backup and restore, and single-setting writes with
read-back (DPI, colours, poll rate, lift-off, sleep, debounce, buttons,
profile switching). Lighting writes work but cannot be read back. No UI yet.

The message layout comes from two MIT-licensed projects, mxw by korkje
(https://github.com/korkje/mxw) and MausMakro by dr89mh
(https://github.com/dr89mh/MausMakro), checked against the mouse itself.
The read commands are not documented anywhere: they follow the pattern of
the few reads Glorious's own software uses (each write command with its top
bit set) and were confirmed on real hardware.
"""
