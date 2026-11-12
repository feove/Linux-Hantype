#!/bin/sh

docker build -t linux-hand .

docker run --rm -it -v "$(pwd)/data:/app/data" linux-hand
