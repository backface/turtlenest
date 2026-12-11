# TurtleNest

v3 Cloud and sharing platform for [Turtlestitch](https://www.turtlestitch.org)

Rewritten from scratch with a backend in [Django](https://www.djangoproject.com/) and some [tailwind](https://tailwindcss.com) and [htmx](https://htmx.org/) on the frontend side.

Currently, supports both the legacy [TurtleCloud](https://github.com/backface/turtleCloud)/[BeetleCloud](https://github.com/bromagosa/beetleCloud) API (deprecated, no longer served, marked for removal) and the new [Snap!](https://snap.berkeley.edu)/[SnapCloud](https://github.com/snap-cloud/snapCloud) API

### How to get started?

    cp env.SAMPLE .env

make sure those values fit your system.

    docker compose up

You also need to create an admin/superuser if you are not importing/migrating from an existing database (as we do):

	docker compose exec django python manage.py createsuperuser

Finally go to: [http://localhost:8000](http://localhost:8000)


### Development

#### Backend

Link (or copy) docker-compose.dev.yml to docker-compose.override.yml 

    cp docker-compose.dev.yml docker-compose.override.yml

This will start Django's development server on port 8000 with hot reloading.
It also starts caddy as local proxy server on port 80 and with SSL on port 443. 
In some cases this is needed for testing. Feel free to adapt ports and other settings
the the docker-compose.override file - it is not tracked by git.

You can the standart Django management script like:

    docker compose exec django python manage.py 

If you don't like docker, you can run turtlenest with [uv](https://docs.astral.sh/uv/). 
Just make sure you configure a valid database in your environment or .env file, see env.SAMPLE. 
Install dependies:
   
    uv sync --frozen

run development server

    uv run manage.py runserver

or using a .env file:

    uv run --env-file .env manage.py runserver

#### Tests

Tests run with Django's built-in test runner against a temporary test database:

    uv run python manage.py test
    uv run python manage.py test apps/projects

When running on the host instead of in docker, point the test run at the
published database port (`POSTGRES_HOST=localhost uv run python manage.py test`);
with direnv, `.envrc` already does this.

Coverage is measured with [coverage.py](https://coverage.readthedocs.io/)
(configured in `pyproject.toml`):

    uv run coverage run manage.py test
    uv run coverage report
    uv run coverage html    # browse htmlcov/index.html


#### Frontend


For styling in frontend development you need to run tailwind to watch and compile the stylesheets.
You need node (22 or newer) and [pnpm](https://pnpm.io/); `corepack enable` picks the pnpm version
set in `package.json`. The build lists templates through `manage.py`, so `SECRET_KEY` must be set
(e.g. through direnv and `.envrc`).
On first use run:

	pnpm install

Then:

    pnpm run dev
    
