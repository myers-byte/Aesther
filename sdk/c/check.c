#define AETHER_IMPLEMENTATION
#include "aether.h"

int main(void) {
    aether client = {getenv("AETHER_URL"), getenv("AETHER_OPERATOR_TOKEN")};
    char text[256];
    double number;
    const char *tricky = "{\"a\":\"\\\"status\\\":\\\"no\\\"\", \"status\" : \"yes\\n\", \"n\": -2.5}";
    if (!aether_text(tricky, "status", text, sizeof text) || strcmp(text, "yes\n")) return 1;
    if (!aether_number(tricky, "n", &number) || number != -2.5 || aether_text(tricky, "b", text, sizeof text)) return 2;
    aether_answer answer = aether_call(&client, "/api/health", NULL);
    if (answer.status != 200 || !aether_text(answer.body, "version", text, sizeof text)) return 3;
    aether_free(&answer);
    answer = aether_guest(&client, "none", "start", NULL);
    if (answer.status != 404 || !aether_text(answer.body, "error", text, sizeof text)) return 4;
    aether_free(&answer);
    answer = aether_job(&client, "host_snapshot", "{}", 60);
    if (answer.status != 200) return 5;
    aether_free(&answer);
    client.url = "http://127.0.0.1:1";
    answer = aether_call(&client, "/api/health", NULL);
    if (answer.status != 0 || !*answer.body) return 6;
    aether_free(&answer);
    puts("PASS: C");
    return 0;
}
