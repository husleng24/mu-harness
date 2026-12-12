#include "mu_host.h"
#include "fake_adapters.h"

#include <stdio.h>

int main(void)
{
    const int values[] = { 7, 9 };
    const unsigned char instruction[] = "Read the fixture and add one";
    size_t i;
    for (i = 0; i < sizeof(values) / sizeof(values[0]); ++i) {
        unsigned char kernel[1024], bytes[512];
        mu_record_t records[16];
        mu_fake_fixture_t fixture;
        mu_model_adapter_t model;
        mu_tool_adapter_t tools;
        mu_host_config_t config = { { 3, 1, 32 }, { NULL, NULL }, mu_fake_authorize, NULL, NULL };
        mu_host_storage_t storage = { kernel, sizeof(kernel), records, 16, bytes, sizeof(bytes) };
        mu_host_result_t result;
        mu_bytes_t task = { instruction, sizeof(instruction) - 1 };
        mu_bytes_t answer;
        mu_fake_init(&fixture, values[i]);
        model = mu_fake_model(&fixture);
        tools = mu_fake_tools(&fixture);
        if (mu_host_run(&config, &model, &tools, &storage, task, &result) != MU_OK ||
            result.kind != MU_HOST_KERNEL_FINISH || result.finish != MU_COMPLETED) {
            fputs("Offline run failed\n", stderr);
            return 1;
        }
        answer = result.context.records[result.context.count - 1].data.decision.text;
        printf("fixture=%d answer=", values[i]);
        if (fwrite(answer.data, 1, answer.size, stdout) != answer.size || putchar('\n') == EOF)
            return 1;
    }
    return 0;
}
