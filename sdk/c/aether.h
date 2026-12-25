/* A client for the AETHER control plane in one header. Link with -lcurl.
 *
 *   #define AETHER_IMPLEMENTATION      in exactly one .c file
 *   #include "aether.h"
 *
 * Bodies and answers are JSON text; aether_text and aether_number take one value out of an answer.
 */
#ifndef AETHER_H
#define AETHER_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    const char *url;   /* for example http://127.0.0.1:8787 */
    const char *token; /* an access key, or NULL */
} aether;

typedef struct {
    long status; /* the HTTP status, or 0 when nothing answered */
    char *body;  /* JSON, or the reason when status is 0; free with aether_free */
} aether_answer;

/* GET when body is NULL, otherwise POST. */
aether_answer aether_call(const aether *client, const char *path, const char *body);
/* Act on a guest: start, stop, checkpoint … */
aether_answer aether_guest(const aether *client, const char *name, const char *action, const char *body);
/* Submit a job and wait for its end. Status is 200 only if it succeeded. */
aether_answer aether_job(const aether *client, const char *kind, const char *payload, int timeout_s);
void aether_free(aether_answer *answer);

/* The first value called key, copied into out. Returns 1 if there was one. */
int aether_text(const char *json, const char *key, char *out, size_t size);
int aether_number(const char *json, const char *key, double *out);

#ifdef __cplusplus
}
#endif
#endif

#ifdef AETHER_IMPLEMENTATION
#include <curl/curl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct {
    char *data;
    size_t size;
} aether_buffer;

static size_t aether_collect(char *data, size_t one, size_t count, void *into) {
    aether_buffer *buffer = (aether_buffer *)into;
    size_t more = one * count;
    char *grown = more <= (64u << 20) - buffer->size ? (char *)realloc(buffer->data, buffer->size + more + 1) : NULL;
    if (!grown) return 0;
    memcpy(grown + buffer->size, data, more);
    buffer->data = grown;
    buffer->size += more;
    grown[buffer->size] = 0;
    return more;
}

static char *aether_join(const char *a, const char *b, const char *c, const char *d) {
    size_t size = strlen(a) + strlen(b) + strlen(c) + strlen(d) + 1;
    char *all = (char *)malloc(size);
    if (all) snprintf(all, size, "%s%s%s%s", a, b, c, d);
    return all;
}

aether_answer aether_call(const aether *client, const char *path, const char *body) {
    aether_answer answer = {0, NULL};
    aether_buffer buffer = {NULL, 0};
    struct curl_slist *headers = curl_slist_append(NULL, "Content-Type: application/json");
    char *url = aether_join(client->url, path, "", ""), *key = NULL;
    CURL *curl = curl_easy_init();
    CURLcode result = CURLE_FAILED_INIT;
    if (client->token && (key = aether_join("Authorization: Bearer ", client->token, "", "")))
        headers = curl_slist_append(headers, key);
    if (curl && url) {
        curl_easy_setopt(curl, CURLOPT_URL, url);
        curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);
        curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, aether_collect);
        curl_easy_setopt(curl, CURLOPT_WRITEDATA, &buffer);
        curl_easy_setopt(curl, CURLOPT_TIMEOUT, 300L);
        curl_easy_setopt(curl, CURLOPT_NOSIGNAL, 1L);
        curl_easy_setopt(curl, CURLOPT_PROTOCOLS_STR, "http,https");
        if (body) curl_easy_setopt(curl, CURLOPT_POSTFIELDS, body);
        result = curl_easy_perform(curl);
        if (result == CURLE_OK) curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &answer.status);
    }
    if (result != CURLE_OK) {
        free(buffer.data);
        buffer.data = aether_join(curl_easy_strerror(result), "", "", "");
    }
    answer.body = buffer.data ? buffer.data : (char *)calloc(1, 1);
    curl_easy_cleanup(curl);
    curl_slist_free_all(headers);
    free(url);
    free(key);
    return answer;
}

aether_answer aether_guest(const aether *client, const char *name, const char *action, const char *body) {
    char *start = aether_join("/api/vms/", name, "/", action);
    aether_answer answer = aether_call(client, start ? start : "", body ? body : "{}");
    free(start);
    return answer;
}

aether_answer aether_job(const aether *client, const char *kind, const char *payload, int timeout_s) {
    char *head = aether_join("{\"kind\":\"", kind, "\",\"payload\":", payload ? payload : "{}");
    char *body = head ? aether_join(head, "}", "", "") : NULL;
    char id[64], state[32], path[96];
    aether_answer answer = aether_call(client, "/api/jobs", body ? body : "{}");
    time_t end = time(NULL) + timeout_s;
    free(head);
    free(body);
    if (answer.status / 100 != 2 || !aether_text(answer.body, "id", id, sizeof id)) return answer;
    snprintf(path, sizeof path, "/api/jobs/%s", id);
    while (time(NULL) <= end) {
        aether_free(&answer);
        answer = aether_call(client, path, NULL);
        if (answer.status != 200 || !aether_text(answer.body, "status", state, sizeof state)) return answer;
        if (!strcmp(state, "completed")) return answer;
        if (!strcmp(state, "failed") || !strcmp(state, "cancelled")) {
            answer.status = 409;
            return answer;
        }
        struct timeval pause = {0, 300000};
        select(0, NULL, NULL, NULL, &pause);
    }
    answer.status = 408;
    return answer;
}

void aether_free(aether_answer *answer) {
    free(answer->body);
    answer->body = NULL;
}

/* Where the value of the first key called so begins. Text is skipped as text, so a value cannot pose as a key. */
static const char *aether_find(const char *json, const char *key) {
    size_t size = strlen(key);
    for (const char *at = json; *at; at++) {
        if (*at != '"') continue;
        const char *begin = ++at;
        while (*at && *at != '"') at += *at == '\\' && at[1] ? 2 : 1;
        if (!*at) return NULL;
        const char *after = at + 1 + strspn(at + 1, " \t\r\n");
        if (*after == ':' && (size_t)(at - begin) == size && !strncmp(begin, key, size))
            return after + 1 + strspn(after + 1, " \t\r\n");
    }
    return NULL;
}

int aether_text(const char *json, const char *key, char *out, size_t size) {
    const char *at = aether_find(json, key);
    size_t used = 0;
    if (!at || *at++ != '"' || !size) return 0;
    for (; *at && *at != '"'; at++) {
        char letter = *at;
        if (letter == '\\' && at[1]) {
            letter = *++at;
            letter = letter == 'n' ? '\n' : letter == 't' ? '\t' : letter == 'r' ? '\r' : letter;
            if (*at == 'u') { /* plain letters only; others become a question mark */
                unsigned code = 0;
                if (sscanf(at + 1, "%4x", &code) != 1 || strlen(at) < 5) return 0;
                letter = code && code < 128 ? (char)code : '?';
                at += 4;
            }
        }
        if (used + 1 >= size) return 0;
        out[used++] = letter;
    }
    out[used] = 0;
    return *at == '"';
}

int aether_number(const char *json, const char *key, double *out) {
    const char *at = aether_find(json, key);
    char *end;
    if (!at) return 0;
    *out = strtod(at, &end);
    return end != at;
}
#endif
