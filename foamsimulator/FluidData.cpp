// VisualSPHysics
// Copyright (C) 2020 Orlando Garcia-Feal orlando@uvigo.es

// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.

// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.

// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <http://www.gnu.org/licenses/>.

#include "FluidData.h"

#include <array>
#include <iostream>
#include "LegacyVtkIO.h"

FluidData::FluidData(double xmin, double xmax, double ymin, double ymax,
                     double zmin, double zmax, double h)
    : bc(xmin, xmax, ymin, ymax, zmin, zmax, h), exclude(false) {

  std::cout << "Number of buckets: " << bc.getBuckets().size() << std::endl;
}

BucketContainer<particle> *FluidData::getBucketContainer() { return &bc; }

void FluidData::setExclusionZone(std::string const &fileName) {
  exclude = true;
  exFile = fileName;
}

bool FluidData::loadFile(std::string const &fileName) {
  legacyvtk::FluidParticles input;
  std::string error;
  if (!legacyvtk::readDualSPHysicsFluid(fileName, input, error)) {
    std::cerr << "ERROR: " << error << std::endl;
    return false;
  }

  for (std::size_t i = 0; i < input.positions.size(); ++i) {
    const auto &p = input.positions[i];
    particle pi;
    pi.pos = p;
    pi.vel = input.velocities[i];
    pi.rhop = input.densities[i];
    bc.addElement(pi, p[0], p[1], p[2]);
  }

  // Remove doubles
  for (auto &bucket : bc.getBuckets()) {
    for (long i = 0; i < bucket.size(); i++) {
      for (long j = 0; j < bucket.size(); j++) {
        if (j != i) {
          if (bucket[i].pos[0] == bucket[j].pos[0] &&
              bucket[i].pos[1] == bucket[j].pos[1] &&
              bucket[i].pos[2] == bucket[j].pos[2]) {
            bucket.erase(bucket.begin() + i);
            i--;
            break;
          }
        }
      }
    }
  }

  // Assign ids
  long idp = 0;
  for (auto &bucket : bc.getBuckets()) { // Iterate over all buckets
    for (auto &pi : bucket) { // Iterate over each particle in the bucket
      pi.id = idp;
      idp++;
    }
  }

  return true;
}
