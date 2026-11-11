#!/bin/sh

docker build -t linux-hand .

docker run --rm -v "$(pwd)/data:/app/data" linux-hand
