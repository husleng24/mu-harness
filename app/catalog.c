#include "catalog.h"
#include <string.h>

/* Suggestions are not a model allowlist. Sources and the scope of native
 * effort support are recorded in docs/providers.md. */
static const mu_catalog_item_t empty[] = {{0}};
static const mu_catalog_item_t codex[] = {
    {"gpt-6.3-astra", "Complex coding and analysis", 272000},
    {"gpt-6.2-sol", "Everyday coding", 500000},
    {"gpt-6.2-astra", "Complex coding and analysis", 272000},
    {"gpt-6-astra", "Coding and analysis", 272000},
    {"gpt-6.1-sol", "Everyday coding", 500000},
    {"gpt-6.1-terra", "General tasks", 500000},
    {"gpt-6-sol", "Everyday coding", 272000},
    {"gpt-6-luna", "Lightweight tasks", 272000},
    {"gpt-5.6-sol", "Everyday coding", 272000},
    {"gpt-5.6-terra", "General tasks", 272000},
    {"gpt-5.6-luna", "Lightweight tasks", 272000},
    {"gpt-5.5", "Previous generation", 272000},
    {0}
};
const mu_catalog_item_t *mu_catalog_models(const char *provider)
{
    static const mu_catalog_item_t anthropic[] = {
        {"claude-sonnet-4-6", "Sonnet", 1000000}, {"claude-opus-4-6", "Opus", 1000000},
        {"claude-haiku-4-5", "Haiku", 200000}, {0}};
    static const mu_catalog_item_t kimi[] = {
        {"kimi-k3.1-pro", "Kimi Pro", 1048576}, {"kimi-k2.7-code", "Kimi Code", 262144}, {0}};
    static const mu_catalog_item_t glm[] = {{"glm-5", "GLM 5", 0}, {"glm-4.7", "GLM 4.7", 0}, {0}};
    static const mu_catalog_item_t deepseek[] = {
        {"deepseek-flash", "Flash", 1000000}, {"deepseek-v4-pro", "V4 Pro", 1000000}, {0}};
    static const mu_catalog_item_t doubao[] = {
        {"doubao-seed-2-0-pro-260215", "Seed Pro", 0}, {"doubao-seed-2-0-lite-260428", "Seed Lite", 0}, {0}};
    static const mu_catalog_item_t gemini[] = {
        {"gemini-3.8-flash", "Flash", 1048576}, {"gemini-3.1-pro-preview", "Pro preview", 1048576}, {0}};
    if (!strcmp(provider, "codex")) return codex;
    if (!strcmp(provider, "anthropic")) return anthropic;
    if (!strcmp(provider, "kimi")) return kimi;
    if (!strcmp(provider, "glm")) return glm;
    if (!strcmp(provider, "deepseek")) return deepseek;
    if (!strcmp(provider, "doubao")) return doubao;
    if (!strcmp(provider, "gemini")) return gemini;
    return empty;
}
const mu_catalog_item_t *mu_catalog_find(const char *provider, const char *model)
{
    const mu_catalog_item_t *item = mu_catalog_models(provider);
    for (; item->id; ++item) if (!strcmp(item->id, model)) return item;
    return NULL;
}
const mu_catalog_item_t *mu_catalog_levels(const char *provider, const char *model)
{
    static const mu_catalog_item_t deepseek[] = {
        {"none", "Turn thinking off", 0}, {"low", "Quick tasks", 0}, {"high", "Complex tasks", 0},
        {"max", "Hardest problems", 0}, {0}};
    /* Ultra and persistent are client strategies, not request-level efforts. */
    static const mu_catalog_item_t standard[] = {
        {"low", "Quick tasks", 0}, {"medium", "Balanced", 0}, {"high", "Complex tasks", 0},
        {"xhigh", "Deeper analysis", 0}, {0}};
    static const mu_catalog_item_t extended[] = {
        {"low", "Quick tasks", 0}, {"medium", "Balanced", 0}, {"high", "Complex tasks", 0},
        {"xhigh", "Deeper analysis", 0}, {"max", "Hardest problems", 0}, {0}};
    if (!strcmp(provider, "deepseek")) return deepseek;
    if (!strcmp(provider, "codex") && mu_catalog_find(provider, model))
        return !strcmp(model, "gpt-5.5") ? standard : extended;
    return empty;
}
int mu_catalog_accepts(const char *provider, const char *model, const char *effort)
{
    const mu_catalog_item_t *level;
    if (!effort) return 1;
    for (level = mu_catalog_levels(provider, model); level->id; ++level)
        if (!strcmp(level->id, effort)) return 1;
    return 0;
}
int mu_catalog_images(const char *provider, const char *model)
{
    if (!mu_catalog_find(provider, model)) return 0;
    return !strcmp(provider, "codex") || !strcmp(provider, "anthropic") || !strcmp(provider, "gemini") ||
        (!strcmp(provider, "deepseek") && !strcmp(model, "deepseek-flash")) ||
        (!strcmp(provider, "kimi") && !strcmp(model, "kimi-k3.1-pro"));
}
