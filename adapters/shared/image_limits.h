#ifndef MU_IMAGE_LIMITS_H
#define MU_IMAGE_LIMITS_H
/** Private image limit per session. One picture per manual USER. */
#define MU_IMAGE_COUNT 4u
/** Maximum normalized PNG bytes per image, before base64. */
#define MU_IMAGE_BYTES (2u * 1024u * 1024u)
#endif
