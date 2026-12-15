// SPDX-License-Identifier: Apache-2.0
package packed_frontier_types;
  typedef struct packed {
    logic [2:0] be;
    logic last;
  } lane_t;

  typedef struct packed {
    logic valid;
    lane_t a;
    logic [1:0][1:0] flags;
  } request_t;
endpackage

module packed_frontier (
  input logic [3:0] seed_i,
  output packed_frontier_types::request_t req_o
);
  packed_frontier_types::request_t request;
  assign request.valid = seed_i[3];
  assign request.a.be = {seed_i[2], seed_i[1] ^ seed_i[0], seed_i[0]};
  assign request.a.last = seed_i[3] ^ seed_i[2];
  assign request.flags = {seed_i[3], seed_i[2], seed_i[1], seed_i[0]};
  assign req_o = request;
endmodule
