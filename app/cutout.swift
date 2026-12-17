// Cuts the cat out of a photo: swift cutout.swift in.jpg out.png
import AppKit
import Vision

let input = URL(fileURLWithPath: CommandLine.arguments[1]), output = URL(fileURLWithPath: CommandLine.arguments[2])
let request = VNGenerateForegroundInstanceMaskRequest()
let handler = VNImageRequestHandler(url: input)
try handler.perform([request])
guard let found = request.results?.first else { fatalError("no cat found in \(input.lastPathComponent)") }
let pixels = try found.generateMaskedImage(ofInstances: found.allInstances, from: handler, croppedToInstancesExtent: true)
let image = CIImage(cvPixelBuffer: pixels)
try CIContext().writePNGRepresentation(of: image, to: output, format: .RGBA8, colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!)
