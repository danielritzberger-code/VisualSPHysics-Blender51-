cmake_minimum_required(VERSION 3.16)
project(VisualSPHysicsFoam LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(OpenMP)

add_executable(visualsphysics_foam
  standalone_main.cpp
  FluidData.cpp
  VtkDWriter.cpp
  LegacyVtkIO.cpp
  Ops.cpp
  DiffuseCalculator.cpp
)

target_compile_options(visualsphysics_foam PRIVATE
  $<$<CXX_COMPILER_ID:GNU,Clang>:-O3>
)
if(OpenMP_CXX_FOUND)
  target_link_libraries(visualsphysics_foam PRIVATE OpenMP::OpenMP_CXX)
endif()

install(TARGETS visualsphysics_foam RUNTIME DESTINATION bin)
