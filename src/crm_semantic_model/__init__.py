"""Convert a HubSpot portal's structure into an Apache Ossie semantic model.

The converter reads structure only (object schemas, properties, pipelines and their
stages, association labels). It never reads a record.
"""

__version__ = "0.1.0.dev0"

# The Ossie revision this package targets. There is no Ossie release with field data
# types, relationship cardinality and nonportable_extensions: the only release, 0.1.1,
# has none of them. So the package pins the 0.3.0.dev0 draft at one commit, and keeps a
# copy of that commit's schema under vendor/ (see vendor/SOURCE.md).
OSSIE_VERSION = "0.3.0.dev0"
OSSIE_COMMIT = "55e6f902c86d84d2a1f01a67b7254a7e0a40ab4c"
OSSIE_SCHEMA_SHA256 = "b19c09a4f917130f0027e97904497cf72fd643e6c88d4d7631c7f36f0862e244"
