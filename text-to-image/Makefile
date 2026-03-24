#!/usr/bin/make

shell:
	docker compose -f docker-compose.yml exec -u 0 text-to-image-api bash

up:
	docker compose -f docker-compose.yml up --build -d

down:
	docker compose -f docker-compose.yml down

log:
	docker logs --follow text-to-image-api-container