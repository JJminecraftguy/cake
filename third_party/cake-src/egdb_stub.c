/* Stand-in egdb64.dll for the comparison test: no database, every lookup is unknown. */
static int lookup(void *h, void *pos, int color, int cl) { return 0; }
static void nothing(void *h) {}
static int zero(void *h) { return 0; }
static struct { void *lookup, *reset, *get, *verify, *close; } driver =
    { (void *)lookup, (void *)nothing, (void *)nothing, (void *)zero, (void *)zero };

__declspec(dllexport) int egdb_identify(const char *dir, int *type, int *pieces) { return 1; }
__declspec(dllexport) void *egdb_open(int a, int b, int c, const char *d, void *msg) { return &driver; }
