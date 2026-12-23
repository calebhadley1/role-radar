"""Channels announce matches. Each one has a `send(match)` method.

`send` returns once the match is delivered, or raises one of the exceptions in
`role_radar.failures`.
"""
