/*
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_HEARTBEAT_H_
#define RCTREE_HEARTBEAT_H_

#include <stdbool.h>

/** Double-flash the status LED instead of a single flash */
void heartbeat_set_fault(bool fault);

#endif
