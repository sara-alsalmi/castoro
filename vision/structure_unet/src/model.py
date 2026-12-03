"""Multi-head U-Net (shared encoder/decoder) and the multi-task loss."""
from __future__ import annotations

import segmentation_models_pytorch as smp
import torch
import torch.nn as nn
import torch.nn.functional as F
from segmentation_models_pytorch.base import SegmentationHead


class StructureUNet(nn.Module):
    """resnet34 U-Net with three heads: lines (3 logits), points (1), symbols (1)."""

    def __init__(self, encoder: str = "resnet34", encoder_weights: str | None = "imagenet",
                 decoder_channels: tuple[int, ...] = (256, 128, 64, 32, 16),
                 symbol_bias: float | None = None):
        super().__init__()
        base = smp.Unet(encoder, encoder_weights=encoder_weights, classes=1,
                        decoder_channels=list(decoder_channels))
        self.encoder, self.decoder = base.encoder, base.decoder
        c = decoder_channels[-1]
        self.lines = SegmentationHead(c, 3, kernel_size=3)
        self.points = SegmentationHead(c, 1, kernel_size=3)
        self.symbols = SegmentationHead(c, 1, kernel_size=3)
        with torch.no_grad():  # start heatmap near 0 (CenterNet prior)
            self.points[0].bias.fill_(-2.19)
            if symbol_bias is not None:  # log-odds of the symbol pixel prior
                self.symbols[0].bias.fill_(symbol_bias)

    def forward(self, x: torch.Tensor) -> dict[str, torch.Tensor]:
        d = self.decoder(self.encoder(x))
        return {"lines": self.lines(d), "points": self.points(d), "symbols": self.symbols(d)}


def heatmap_focal_loss(logits: torch.Tensor, target: torch.Tensor, alpha: float = 2.0,
                       beta: float = 4.0, pos_thr: float = 0.9) -> torch.Tensor:
    """Penalty-reduced focal loss (CenterNet). Positives = target >= pos_thr
    (Gaussian peaks of sub-pixel centres are < 1 after rendering/resampling)."""
    p = torch.sigmoid(logits.float()).clamp(1e-4, 1 - 1e-4)
    pos = target >= pos_thr
    pos_loss = -((1 - p) ** alpha * torch.log(p))[pos].sum()
    neg_loss = -(((1 - target) ** beta) * p ** alpha * torch.log(1 - p))[~pos].sum()
    return (pos_loss + neg_loss) / pos.sum().clamp(min=1)


class MultiTaskLoss(nn.Module):
    def __init__(self, weights: dict[str, float], line_class_weights: list[float] | None,
                 focal_alpha: float = 2.0, focal_beta: float = 4.0):
        super().__init__()
        self.w = weights
        cw = torch.tensor(line_class_weights, dtype=torch.float32) if line_class_weights else None
        self.register_buffer("cw", cw if cw is not None else torch.ones(3))
        self.dice_mc = smp.losses.DiceLoss(mode="multiclass", from_logits=True)
        self.dice_bin = smp.losses.DiceLoss(mode="binary", from_logits=True)
        self.alpha, self.beta = focal_alpha, focal_beta

    def forward(self, out: dict[str, torch.Tensor], batch: dict[str, torch.Tensor]
                ) -> tuple[torch.Tensor, dict[str, float]]:
        lo = out["lines"].float()
        l_lines = self.dice_mc(lo, batch["lines"]) + F.cross_entropy(lo, batch["lines"], weight=self.cw)
        l_points = heatmap_focal_loss(out["points"], batch["points"], self.alpha, self.beta)
        so = out["symbols"].float()
        l_sym = self.dice_bin(so, batch["symbols"]) + F.binary_cross_entropy_with_logits(so, batch["symbols"])
        total = self.w["lines"] * l_lines + self.w["points"] * l_points + self.w["symbols"] * l_sym
        comp = {"lines": l_lines, "points": l_points, "symbols": l_sym, "total": total}
        return total, {k: v.detach().item() for k, v in comp.items()}
