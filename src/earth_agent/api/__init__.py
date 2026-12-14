"""The FastAPI service.

Answers are produced as asynchronous jobs rather than long-held requests, because
free-tier hosts cap request duration and sleep when idle. A client submits a
question, polls for progress, and receives the finished answer with its full
provenance block.

Also responsible for accounts, the free-tier quota (20 answers a month), rate
limits, and the audit log that records the inputs, outputs, dataset versions and
timings behind every published number.

Built across P4-01 to P4-13.
"""
