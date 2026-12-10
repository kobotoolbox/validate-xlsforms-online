# Caddy with the rate limiting module, which is not part of the standard build.
FROM caddy:2.11.9-builder@sha256:debf8261e1329521375b2b780e854f0fd0f34d47d866df1cd31647f21b139257 AS build
RUN xcaddy build v2.11.9 --with github.com/mholt/caddy-ratelimit@v0.1.0


FROM caddy:2.11.9@sha256:05d7be1eb161002c57802c6e55758fb833decec4de0ad085a91306d42c7dba41
COPY --from=build /usr/bin/caddy /usr/bin/caddy
