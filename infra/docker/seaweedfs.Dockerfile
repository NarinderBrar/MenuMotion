FROM golang:1.27.3-alpine@sha256:fa3d596898d9f126af7c01d14ee7597bab3f39cccf392ef36b69fe77cd681f18 AS build
WORKDIR /src
# Official 4.53 release commit; only x/net is advanced to its security fix.
ADD --checksum=sha256:37dc31dc94a2967c9524a7b7fe44c8b7ebccaa7cfcabf3674ad2f6bfc1bbf383 https://codeload.github.com/seaweedfs/seaweedfs/tar.gz/4ab66fb76da83700739f5839e62fcaf15fb7d02a /tmp/source.tar.gz
RUN tar -xzf /tmp/source.tar.gz --strip-components=1 -C /src
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
RUN go get golang.org/x/net@v0.62.0 && go build -p 4 -trimpath -ldflags="-s -w" -o /out/weed ./weed

FROM chrislusf/seaweedfs:4.53@sha256:ccad23e18639c8b98cee17e7100b95830a06077b56d8e5b006d6dcf8ec5e94a0
COPY --from=build /out/weed /usr/bin/weed
