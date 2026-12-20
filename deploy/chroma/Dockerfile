# ChromaDB for production. The official image runs as root and has no folder for its
# data. This adds one thing: an empty /data that belongs to user 10002. A new Docker
# volume takes over the owner of the folder it is mounted on, so ChromaDB can write there
# without ever being root.
#
# Keep the version equal to chromadb-client in backend/pyproject.toml.
FROM chromadb/chroma:1.5.9@sha256:1e0b73a187a28757c572acba508c46f48c9e8b0acaf5c20e6d95cdedce1acdf6

RUN mkdir /data && chown 10002:10002 /data

USER 10002:10002
