# Caddy for the demo server: it gets the HTTPS certificate and passes everything on to nginx.
#
# Two things are changed in the official image, so that the container can run as a normal
# user with no special right at all:
# - The official program carries a right to open ports below 1024 (a "file capability").
#   It is taken away. Inside a container Docker lets every user open these ports anyway,
#   and with the right on it the program would not even start in a container that has
#   dropped all capabilities.
# - /data belongs to user 10003. A new Docker volume takes over the owner of the folder it
#   is mounted on, so Caddy can save its certificates there without ever being root.
FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0

RUN setcap -r /usr/bin/caddy && chown -R 10003:10003 /data /config

COPY Caddyfile /etc/caddy/Caddyfile

USER 10003:10003
