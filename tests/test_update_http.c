#include "update/transport.h"
#include "check.h"
#include <curl/curl.h>

#define ROOT "https://github.com/husleng24/mu-harness/releases/download/"
#define CDN "https://release-assets.githubusercontent.com/"

static int unused(void *context, const void *data, size_t n)
{
    (void)context; (void)data; (void)n;
    CHECK(0);
    return 0;
}

int main(void)
{
    mu_update_transfer_t *transfer = NULL;
    volatile sig_atomic_t stop = 1;
    const char target[] = "linux-x86_64-gnu-full-v1";
    CHECK(mu_update_redirect(ROOT "v1.2.3/mu-update-v1.json", 0));
    CHECK(mu_update_redirect(CDN "github-production-release-asset/1/2?x=1", 0));
    CHECK(mu_update_redirect(CDN "github-production-release-asset/1/2?x=1", 1));
    CHECK(!mu_update_redirect(CDN, 1));
    CHECK(!mu_update_redirect(CDN "path#other", 1));
    CHECK(!mu_update_redirect("https://release-assets.githubusercontent.com:8443/file", 1));
    CHECK(!mu_update_redirect(ROOT "v1.2.3-beta/mu-update-v1.json", 0));
    CHECK(!mu_update_redirect(ROOT "v1.2.3/mu-update-v1.json", 1));
    CHECK(!mu_update_redirect(ROOT "../other/mu-update-v1.json", 0));
    CHECK(!mu_update_redirect(ROOT "v1.2.3/other", 0));
    CHECK(!mu_update_redirect("https://release-assets.githubusercontent.com.example.org/path", 0));
    CHECK(!mu_update_redirect("https://user@release-assets.githubusercontent.com/path", 0));
    CHECK(!mu_update_redirect("http://release-assets.githubusercontent.com/file", 0));
    CHECK(!mu_update_redirect(CDN "file\n", 0));
    CHECK(curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK);
    CHECK(mu_update_start(&transfer, target, NULL, 5000, unused, NULL, &stop));
    CHECK(!transfer);
    stop = 0;
    CHECK(mu_update_start(&transfer, target, "0.2.0/other", 15000, unused, NULL, &stop));
    CHECK(!transfer);
    CHECK(!mu_update_start(&transfer, target, "0.2.0", 15000, unused, NULL, &stop));
    /* Construction must never itself send an HTTP request. */
    stop = 1;
    {
        int done = 0;
        uint64_t delay = 0;
        CHECK(mu_update_poll(transfer, 0, &done, &delay));
        CHECK(!done);
    }
    mu_update_close(transfer);
    curl_global_cleanup();
    return 0;
}
