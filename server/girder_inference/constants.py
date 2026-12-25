"""Every name the Inference Engine plugin writes (D66, #444). None is shared with
SegQueue14 or Janus-M. Renaming any of these without a migration orphans data."""

#: Members may list and download models. Girder site admins may too, and are the only
#: ones who register, deprecate and manage members.
USER_GROUP = "inference-users"

#: Bundles live at Models/<name>/<version>/<bundle>.zip. Admin-only in Girder's own
#: access: model users download only through the plugin.
COLLECTION_NAME = "Models"

#: Mongo collections. ``inference_download`` is append-only: nothing updates or deletes.
MODEL_COLLECTION = "inference_model"
DOWNLOAD_COLLECTION = "inference_download"

#: Settings, set by an admin or the module's release workflow with PUT system/setting.
SETTING_MODULE_MIN = "inference.module_min_version"
SETTING_MODULE_LATEST = "inference.module_latest_version"

STATUS_CURRENT = "current"
STATUS_DEPRECATED = "deprecated"

#: Refusal codes (the body is {code, message}).
ERR_NOT_USER = "not_an_inference_user"
ERR_NOT_ADMIN = "not_an_inference_admin"
ERR_INVALID_BUNDLE = "invalid_bundle"
ERR_DUPLICATE = "duplicate_release"
ERR_NO_MODEL = "no_such_model"
ERR_NO_FILE = "no_such_file"
ERR_NO_USER = "no_such_user"
ERR_IMMUTABLE = "release_immutable"
ERR_BAD_REQUEST = "bad_request"
ERR_MISSING = "bundle_missing"
#: inference-users or Models exists but a non-admin made it or can manage it (#450).
ERR_UNTRUSTED_GROUP = "inference_group_untrusted"
ERR_UNTRUSTED_STORAGE = "models_collection_untrusted"
