#include "picker.h"
#include "catalog.h"
#ifdef MU_WITH_RUN
#include "provider.h"
#endif
#include <stdio.h>
#include <string.h>

/* An unavailable saved service can be replaced explicitly. Browsing the
 * first compiled service never makes it the effective provider. */
static const char *service(mu_tui_picker_t *p, const char *name, int direction)
{
#ifdef MU_WITH_RUN
    size_t i, selected, count, used = 0;
    const mu_provider_choice_t *choices = mu_provider_choices(&count);
    if (!count) return "No compiled model service";
    for (selected = 0; selected < count; ++selected)
        if (!strcmp(name, choices[selected].name)) break;
    if (selected == count) selected = 0;
    if (direction) selected = (selected + (direction < 0 ? count - 1 : 1)) % count;
    p->provider = choices[selected].name;
    p->tabs[0] = 0;
    if (count == 1) return NULL;
    for (i = 0; i < count; ++i) {
        int n = snprintf(p->tabs + used, sizeof(p->tabs) - used, i == selected ? "%s[%s]" : "%s%s",
            i ? "  " : "", choices[i].name);
        if (n < 0 || (size_t)n >= sizeof(p->tabs) - used) return "Provider list exceeds picker capacity";
        used += (size_t)n;
    }
    return NULL;
#else
    (void)p; (void)name; (void)direction;
    return "Choose /model after building with a model service";
#endif
}
/* The highlight may move, but the star always identifies the applied value.
 * A custom model remains selectable even when absent from the local catalog. */
static int populate(mu_tui_picker_t *picker, mu_tui_menu_t *menu, const mu_tui_setup_t *s)
{
    const char *model = picker->model, *provider = picker->provider;
    const mu_catalog_item_t *item = model ? mu_catalog_levels(provider, model) : mu_catalog_models(provider);
    size_t count = 0, current = 0, capacity = sizeof(picker->items) / sizeof(*picker->items);
    int same = s->options.model && !strcmp(provider, s->options.provider);
    const char *active = same ? s->options.model : NULL;
    if (model) {
        if (!item->id) return 0;
        same = same && !strcmp(model, s->options.model);
        active = same ? s->options.effort : NULL;
        if (same && !active) current = 1;
        picker->items[count++] = (mu_tui_choice_t){"default", "Use provider default"};
    }
    for (; item->id; ++item) {
        if (count == capacity) return 0;
        picker->items[count++] = (mu_tui_choice_t){item->id, item->hint};
        if (active && !strcmp(active, item->id)) current = count;
    }
    if (!model) {
        if (active && !current) {
            if (count == capacity) return 0;
            picker->items[count++] = (mu_tui_choice_t){active, "Custom model"};
            current = count;
        }
        if (count == capacity) return 0;
        picker->items[count++] = (mu_tui_choice_t){"Custom ID...", "Type a model ID"};
    }
    *menu = (mu_tui_menu_t){.items = picker->items, .count = count,
        .selected = current ? current - 1 : 0, .current = current,
        .kind = model ? MU_MENU_LEVELS : MU_MENU_MODELS, .subject = model ? model : provider,
        .tabs = model || !picker->tabs[0] ? NULL : picker->tabs};
    return 1;
}
const char *mu_tui_picker_open(mu_tui_picker_t *p, mu_tui_menu_t *menu,
    const mu_tui_setup_t *s, mu_tui_setup_action_t action)
{
    const char *error = service(p, s->options.provider, 0);
    if (error) return error;
    p->model = action == MU_SETUP_THINKING ? s->options.model : NULL;
    return populate(p, menu, s) ? NULL : "Model picker capacity exceeded";
}
const char *mu_tui_picker_key(mu_tui_picker_t *p, mu_tui_menu_t *menu,
    mu_tui_setup_t *s, mu_tui_editor_t *input, mu_tui_input_t key)
{
    const char *effort = NULL;
    if (menu->tabs && (key.kind == MU_KEY_LEFT || key.kind == MU_KEY_RIGHT)) {
        const char *error = service(p, p->provider, key.kind == MU_KEY_LEFT ? -1 : 1);
        if (!error && populate(p, menu, s)) return NULL;
        *menu = (mu_tui_menu_t){0};
        return error ? error : "Model picker capacity exceeded";
    }
    if (key.kind != MU_KEY_ENTER) return NULL;
    if (menu->kind == MU_MENU_MODELS) {
        if (menu->selected == menu->count - 1) {
            char prefix[48];
            int n = snprintf(prefix, sizeof(prefix), "/model %s ", p->provider);
            *menu = (mu_tui_menu_t){0}; s->panel = 0;
            if (n < 0 || (size_t)n >= sizeof(prefix) || !mu_tui_editor_set(input, prefix)) return "Cannot fill model prefix";
            return "Type a model ID and press Enter; /thinking selects an available level";
        }
        p->model = menu->items[menu->selected].text;
        if (mu_catalog_levels(p->provider, p->model)->id) {
            if (populate(p, menu, s)) return NULL;
            *menu = (mu_tui_menu_t){0};
            return "Thinking picker capacity exceeded";
        }
    } else if (menu->selected) effort = menu->items[menu->selected].text;
    *menu = (mu_tui_menu_t){0};
    return mu_tui_setup_select(s, p->provider, p->model, effort);
}
