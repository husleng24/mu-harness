#ifndef MU_MCP_SCHEMA_H
#define MU_MCP_SCHEMA_H
#include "shared/json.h"

/** For a declaration pass NULL for arguments. For a call use the same
 * predicate with the decoded object. Unsupported constraints fail closed. */
int mu_mcp_schema(yyjson_val *schema, yyjson_val *arguments);
#endif
