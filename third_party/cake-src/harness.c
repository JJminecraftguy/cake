/* Loads a Cake DLL, sends it each line of a file as a command and prints the replies. */
#include <windows.h>
#include <stdio.h>
#include <string.h>

typedef int (WINAPI *command_fn)(char *, char *);

int main(int argc, char **argv)
{
    static char line[512], reply[4096];
    HMODULE dll = LoadLibraryA(argv[1]);
    if (!dll) { fprintf(stderr, "cannot load %s: %lu\n", argv[1], GetLastError()); return 1; }
    command_fn command = (command_fn)GetProcAddress(dll, "enginecommand");
    FILE *f = fopen(argv[2], "r");
    if (!command || !f) return 1;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        printf("> %s\n", line);
        reply[0] = 0;
        command(line, reply);
        printf("%s\n", reply);
        fflush(stdout);
    }
    return 0;
}
