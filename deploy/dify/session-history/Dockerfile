FROM langgenius/dify-api:1.17.1
WORKDIR /app/api
COPY localmm_history.py controllers/console/app/localmm_history.py
# Register before Dify attaches the namespace to the Flask blueprint.
# A changed upstream initializer needs a compatibility review.
RUN echo "8c40544c7732bf72ffd4e51099a6e985992746e56a980fb2886bd0400bd7c48f  controllers/console/__init__.py" | sha256sum -c - \
 && sed -i '/^RESOURCE_MODULES = (/a\    "controllers.console.app.localmm_history",' controllers/console/__init__.py
