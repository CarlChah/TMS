"""The what-if lab: replay the same two weeks with and without a disruption.

Every arm of a comparison is a full run of the live engine in its own process and
its own in-memory database, so nothing here touches the carrier's live data.
"""
