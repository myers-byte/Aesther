cmake_minimum_required(VERSION 3.22.1)
project(aether_device LANGUAGES CXX)
add_library(aether_device SHARED device_runtime.cpp)
target_compile_options(aether_device PRIVATE -Wall -Wextra -Werror=return-type)
