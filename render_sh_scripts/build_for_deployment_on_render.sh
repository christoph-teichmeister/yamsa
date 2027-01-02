#!/usr/bin/env bash
# Build file for render.com

# Exit on error
set -o errexit

echo "" && echo "pip install --upgrade pip && pip install -U pip uv"
pip install --upgrade pip && pip install -U pip uv

# django-pwa-courier is a git dependency, which pip cannot hash-check: it comes in with `pip install .` below
echo "" && echo "uv export --locked --format=requirements.txt --no-dev --no-emit-project --no-emit-package django-pwa-courier > /tmp/requirements.txt"
uv export --locked --format=requirements.txt --no-dev --no-emit-project --no-emit-package django-pwa-courier --output-file /tmp/requirements.txt

echo "" && echo "pip install --no-cache-dir -r /tmp/requirements.txt"
pip install --no-cache-dir -r /tmp/requirements.txt

echo "" && echo "pip install --no-cache-dir ."
pip install --no-cache-dir .
rm /tmp/requirements.txt

echo "" && echo "corepack enable"
corepack enable

echo "" && echo "yarn install --immutable"
yarn install --immutable

# https://github.com/django-webpack/django-webpack-loader?tab=readme-ov-file#using-in-production
echo "" && echo "yarn webpack --progress --bail --mode=production"
yarn webpack --progress --bail --mode=production

echo "" && echo "python manage.py collectstatic --no-input"
python manage.py collectstatic --no-input

echo "" && echo "python manage.py compilemessages"
python manage.py compilemessages

echo "" && echo "python manage.py migrate"
python manage.py migrate

echo "" && echo "python manage.py deleteorphanedmedia --noinput"
# https://pypi.org/project/django-cloudinary-storage/#deleteorphanedmedia
# Cleanup only: a failure here must not abort a build whose migrations have already run
python manage.py deleteorphanedmedia --noinput || echo "deleteorphanedmedia failed"
