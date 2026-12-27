#ifndef MU_CATALOG_H
#define MU_CATALOG_H
#include <stddef.h>
/** @file catalog.h
 * @brief Local model suggestions and native reasoning options, not account data.
 */
/** One static ASCII option, terminated by an entry with a NULL id. */
typedef struct {
    const char *id; /**< Exact provider identifier, never an alias to translate. */
    const char *hint; /**< Short description, not a compatibility guarantee. */
    size_t window; /**< Model reference window in tokens; zero if unknown or not a model. */
} mu_catalog_item_t;
/** Borrow a static list of suggestions for a named provider, possibly empty.
 * No I/O, default selection or restriction on custom IDs. The caller selects
 * which compiled providers to offer.
 * @param[in] provider Non-NULL service name, independent of the current build.
 * @return Immutable process-lifetime array ending with a NULL id. */
const mu_catalog_item_t *mu_catalog_models(const char *provider);
/** Look up an exact local model without probing the account or network.
 * @param[in] provider Non-NULL service name.
 * @param[in] model Non-NULL model ID.
 * @return Borrowed static entry, or NULL for an unlisted pair. */
const mu_catalog_item_t *mu_catalog_find(const char *provider, const char *model);
/** Borrow the static list of explicit native levels for a provider/model.
 * An empty list permits only the provider default (omit the field).
 * @param[in] provider Non-NULL service name.
 * @param[in] model Non-NULL model ID, including custom IDs.
 * @return Immutable process-lifetime array ending with a NULL id. */
const mu_catalog_item_t *mu_catalog_levels(const char *provider, const char *model);
/** Check an explicit level against the same options used for selection.
 * @param[in] provider Non-NULL service name.
 * @param[in] model Non-NULL model ID.
 * @param[in] effort Explicit native level or NULL to omit the field.
 * @return Nonzero for NULL or a listed level. Does not check account access. */
int mu_catalog_accepts(const char *provider, const char *model, const char *effort);
/** Local evidence of PNG support for this exact provider/model pair.
 * @param[in] provider Provider identifier from the local selection.
 * @param[in] model Exact model identifier for that provider.
 * @return Nonzero for a listed image-capable pair. No account or endpoint check.
 */
int mu_catalog_images(const char *provider, const char *model);
#endif
