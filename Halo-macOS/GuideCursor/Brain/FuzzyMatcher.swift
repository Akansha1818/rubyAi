import Foundation

class FuzzyMatcher {
    /// Find the best matching UI element for a target name.
    func findElement(target: String, in elements: [UIElement]) -> UIElement? {
        let targetLower = target.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        guard !targetLower.isEmpty else { return nil }

        var bestMatch: UIElement?
        var bestScore: Double = 0

        for element in elements {
            let label = element.label.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
            guard !label.isEmpty else { continue }

            // Exact match
            if label == targetLower {
                return element
            }

            // Contains match
            if targetLower.contains(label) || label.contains(targetLower) {
                let score = Double(targetLower.count) / Double(max(label.count, 1))
                if score > bestScore {
                    bestScore = score
                    bestMatch = element
                }
            }

            // Word overlap
            let targetWords = Set(targetLower.split(separator: " ").map(String.init))
            let labelWords = Set(label.split(separator: " ").map(String.init))
            let overlap = targetWords.intersection(labelWords).count
            if overlap > 0 {
                let score = Double(overlap) / Double(max(targetWords.count, 1)) * 0.8
                if score > bestScore {
                    bestScore = score
                    bestMatch = element
                }
            }
        }

        return bestScore > 0.3 ? bestMatch : nil
    }
}
