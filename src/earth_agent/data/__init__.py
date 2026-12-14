"""Ingestion, and the derived per-district store the product actually reads.

Raw NASA granules are far too large to process while a user waits, and free-tier
hosting cannot touch them at all. So the expensive work happens offline:

    NASA granules  ->  spatial subset  ->  zonal statistics per district
                   ->  small versioned Parquet files  ->  served to users

Every derived row records the source product, version, run type and granule range
it came from, so a published number can always be traced back to the granule that
produced it, and re-verified when NASA upgrades a provisional run to final.

Built across P1-02 to P1-11.
"""
