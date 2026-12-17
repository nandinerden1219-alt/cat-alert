import SwiftUI

enum Mood { case asleep, happy, angry }

private func picture(_ name: String) -> Image {
    Image(nsImage: Bundle.main.image(forResource: name) ?? NSImage())
}

struct AngryCat: View {
    var height: CGFloat

    var body: some View {
        picture("angry").resizable().scaledToFit().frame(height: height)
            .colorMultiply(Color(red: 1, green: 0.72, blue: 0.66))
            .overlay {
                GeometryReader { box in  // eyebrows over this photo's eyes; move them if angry.jpg changes
                    brow(24).position(x: box.size.width * 0.29, y: box.size.height * 0.215)
                    brow(-24).position(x: box.size.width * 0.65, y: box.size.height * 0.215)
                }
            }
    }

    private func brow(_ degrees: Double) -> some View {
        Capsule().fill(Color(red: 0.2, green: 0.1, blue: 0.08))
            .frame(width: height * 0.13, height: height * 0.026).rotationEffect(.degrees(degrees))
    }
}

/// The cat at moment `t` (seconds). Everything that moves is computed from `t`.
struct PetView: View {
    let mood: Mood
    let t: Double

    var body: some View {
        ZStack {
            switch mood {
            case .happy:
                hearts
                picture("happy").resizable().scaledToFit().frame(height: 160).modifier(Breath(t: t))
            case .angry:
                AngryCat(height: 180).offset(x: 3 * sin(t * 45), y: 8)
                Text("💢").font(.system(size: 36)).offset(x: 62, y: -72)
            case .asleep:
                picture("happy").resizable().scaledToFit().frame(height: 160)
                    .grayscale(0.9).opacity(0.8).modifier(Breath(t: t))
                Text("z z").font(.system(size: 24, weight: .heavy, design: .rounded))
                    .foregroundStyle(.white).shadow(color: .black, radius: 2).offset(x: 66, y: -70 + 3 * sin(t * 1.5))
            }
        }
        .frame(width: 200, height: 200)
    }

    private var hearts: some View {
        ForEach(0..<3) { i in
            let phase = (t / 3 + Double(i) / 3).truncatingRemainder(dividingBy: 1)
            Image(systemName: "heart.fill").font(.system(size: 15 + CGFloat(i) * 3))
                .foregroundStyle(Color(red: 1, green: 0.45, blue: 0.58)).opacity(1 - phase)
                .offset(x: CGFloat(i - 1) * 52 + 5 * sin(t * 2 + Double(i)), y: -40 - 50 * phase)
        }
    }
}

private struct Breath: ViewModifier {
    let t: Double
    func body(content: Content) -> some View {
        content.scaleEffect(x: 1, y: 1 + 0.015 * sin(t * 2.5), anchor: .bottom).offset(y: 18)
    }
}

/// Cats over the whole screen, `t` seconds after they started to appear. The back is solid from the first moment.
struct SwarmView: View {
    let size: CGSize
    let t: Double

    var body: some View {
        let step = CGSize(width: 135, height: 130)
        let columns = Int(size.width / step.width) + 2, rows = Int(size.height / step.height) + 2
        ZStack {
            Color(red: 1, green: 0.8, blue: 0.84)
            ForEach(0..<(columns * rows), id: \.self) { i in
                let mess = Double((i * 7919) % 101) / 101  // 0..<1, the same for each cat every time
                let grown = min(1, max(0, (t - mess * 0.9) * 5))
                AngryCat(height: 190 + 70 * mess)
                    .rotationEffect(.degrees((mess - 0.5) * 36 + 4 * sin(t * 9 + mess * 20)))
                    .scaleEffect(grown)
                    .position(x: CGFloat(i % columns) * step.width + 40 * (mess - 0.5),
                              y: CGFloat(i / columns) * step.height + 30 * (mess - 0.5))
            }
            AngryCat(height: size.height * 0.95).scaleEffect(0.15 + 0.85 * min(1, t / 1.5))
                .offset(x: 5 * sin(t * 45))
        }
        .frame(width: size.width, height: size.height).clipped()
    }
}
