#define AETHER_IMPLEMENTATION
#include "aether.hpp"

int main() {
    const aether_cpp::Client client(std::getenv("AETHER_URL"), std::getenv("AETHER_OPERATOR_TOKEN"));
    if (!client.get("/api/health").text("version")) return 1;
    try {
        client.guest("none", "start");
        return 2;
    } catch (const aether_cpp::Error &error) {
        if (error.status != 404 || std::string(error.what()).empty()) return 3;
    }
    client.job("host_snapshot");
    std::puts("PASS: C++");
}
