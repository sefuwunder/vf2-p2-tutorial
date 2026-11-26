// Validate a tutorial script with vf2-recomp's own parser (src/host/input_script.cpp).
#include "input_script.h"
#include <cstdio>

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: check_script <file>\n"); return 2; }
    input_script s;
    std::string err;
    if (!s.load(argv[1], err)) {
        fprintf(stderr, "PARSE FAIL: %s\n", err.c_str());
        return 1;
    }
    printf("parsed ok: %zu events, end frame %llu, %zu shots\n",
           s.events.size(), (unsigned long long)s.end, s.shots.size());
    // every P2 press/release must be on IN2 with one of the known masks
    const uint8_t p2masks = 0x01 | 0x02 | 0x04 | 0x10 | 0x20 | 0x40 | 0x80;
    for (const auto &e : s.events)
        if (e.port == input_script::IN2 && (e.mask & ~p2masks)) {
            fprintf(stderr, "BAD P2 MASK %02x at frame %llu\n",
                    e.mask, (unsigned long long)e.frame);
            return 1;
        }
    printf("all P2 events use known IN2 masks\n");
    return 0;
}
