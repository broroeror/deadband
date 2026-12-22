"""Glorious wireless mice (Model D Wireless and its family).

Status: the protocol module, the read-only probe and the backup are tested
on a Model D Wireless over the cable; single-setting writes are being tested.

The message layout comes from two MIT-licensed projects, mxw by korkje
(https://github.com/korkje/mxw) and MausMakro by dr89mh
(https://github.com/dr89mh/MausMakro), checked against the mouse itself.
The read commands are not documented anywhere: they follow the pattern of
the few reads Glorious's own software uses (each write command with its top
bit set) and were confirmed on real hardware.
"""
