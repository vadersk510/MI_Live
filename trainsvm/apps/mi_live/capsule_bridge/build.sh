#!/bin/bash
# Rebuild capsule_bridge on a Linux x86_64 PC (the Jetson uses the ready-made binary through box64).
cd "$(dirname "$0")"
INC=../../../hardware/eeg_headphones/Capsule_2.0.59/CapsuleAPI/Linux/Include
g++ -O2 -Wall -std=gnu++17 -D_GNU_SOURCE -I"$INC" capsule_bridge.cpp -L. -lCapsuleClient -lpthread -Wl,-rpath,'$ORIGIN' -o capsule_bridge
