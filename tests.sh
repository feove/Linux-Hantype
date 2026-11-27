#!/usr/bin/env bash

set -e

PYTHONPATH=src python src/tests/segmentation.py
PYTHONPATH=src python src/tests/suggestions.py
