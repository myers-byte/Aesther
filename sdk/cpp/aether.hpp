// A client for the AETHER control plane in C++17, over ../c/aether.h. Link with -lcurl.
// Define AETHER_IMPLEMENTATION in exactly one .cpp file before including it.
#pragma once

#include <optional>
#include <stdexcept>
#include <string>
#include <utility>

#include "../c/aether.h"

namespace aether_cpp {

/// A refusal or failure, in the control plane's own words.
class Error : public std::runtime_error {
public:
    Error(long status, const std::string &message) : std::runtime_error(message), status(status) {}
    const long status;
};

/// JSON text, with simple questions.
class Answer {
public:
    explicit Answer(std::string json) : json(std::move(json)) {}
    std::optional<std::string> text(const std::string &key) const {
        std::string found(json.size() + 1, '\0');
        if (!aether_text(json.c_str(), key.c_str(), found.data(), found.size())) return std::nullopt;
        found.resize(found.find('\0'));
        return found;
    }
    std::optional<double> number(const std::string &key) const {
        double found;
        return aether_number(json.c_str(), key.c_str(), &found) ? std::optional(found) : std::nullopt;
    }
    const std::string json;
};

class Client {
public:
    explicit Client(std::string url = "http://127.0.0.1:8787", std::string token = "")
        : url_(std::move(url)), token_(std::move(token)) {}

    Answer get(const std::string &path) const { return take(aether_call(&plain(), path.c_str(), nullptr)); }
    Answer post(const std::string &path, const std::string &body = "{}") const {
        return take(aether_call(&plain(), path.c_str(), body.c_str()));
    }
    Answer guest(const std::string &name, const std::string &action, const std::string &body = "{}") const {
        return take(aether_guest(&plain(), name.c_str(), action.c_str(), body.c_str()));
    }
    Answer job(const std::string &kind, const std::string &payload = "{}", int timeout_s = 600) const {
        return take(aether_job(&plain(), kind.c_str(), payload.c_str(), timeout_s));
    }

private:
    const aether &plain() const {
        plain_ = {url_.c_str(), token_.empty() ? nullptr : token_.c_str()};
        return plain_;
    }
    static Answer take(aether_answer raw) {
        const long status = raw.status;
        Answer answer{raw.body};
        aether_free(&raw);
        if (status / 100 != 2) throw Error(status, answer.text("error").value_or(answer.json));
        return answer;
    }
    std::string url_, token_;
    mutable aether plain_{};
};

}  // namespace aether_cpp
